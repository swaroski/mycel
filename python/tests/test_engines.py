"""One small question with a known answer for each engine that no included
solver uses, to see that the versions `pyproject.toml` allows do what a solver
would ask of them. An engine that is not installed is passed over."""

import math

import pytest


def test_simpy_queue_matches_the_formula():
    simpy = pytest.importorskip("simpy")
    import random

    rng, env, waits = random.Random(1), simpy.Environment(), []
    desk = simpy.Resource(env)

    def customer():
        came = env.now
        with desk.request() as turn:
            yield turn
            waits.append(env.now - came)
            yield env.timeout(rng.expovariate(1.0))

    def arrivals():
        while True:
            yield env.timeout(rng.expovariate(0.5))
            env.process(customer())

    env.process(arrivals())
    env.run(until=100_000)
    # One desk that is busy half the time: the mean wait is 0.5 / (1 - 0.5) = 1.
    assert sum(waits) / len(waits) == pytest.approx(1, abs=0.1)


def test_sympy_solves_exactly():
    sympy = pytest.importorskip("sympy")
    x = sympy.symbols("x", positive=True)
    assert sympy.solve(sympy.diff(x**3 - 6 * x, x), x) == [sympy.sqrt(2)] and sympy.integrate(sympy.exp(-(x**2)), (x, 0, sympy.oo)) == sympy.sqrt(sympy.pi) / 2


def test_networkx_flow_equals_cut():
    nx = pytest.importorskip("networkx")
    g = nx.DiGraph()
    g.add_weighted_edges_from([("s", "a", 3), ("s", "b", 2), ("a", "b", 1), ("a", "t", 2), ("b", "t", 3)], weight="capacity")
    assert nx.maximum_flow_value(g, "s", "t") == nx.minimum_cut_value(g, "s", "t") == 5


def test_duckdb_and_polars_agree(tmp_path):
    duckdb, pl = pytest.importorskip("duckdb"), pytest.importorskip("polars")
    file = tmp_path / "sales.csv"
    file.write_text("shop,units\n" + "".join(f"{'ab'[i % 2]},{i}\n" for i in range(1000)))
    one = duckdb.sql(f"SELECT shop, SUM(units) FROM '{file}' GROUP BY shop ORDER BY shop").fetchall()
    two = pl.scan_csv(file).group_by("shop").agg(pl.col("units").sum()).sort("shop").collect().rows()
    assert [(a, int(b)) for a, b in one] == [(a, int(b)) for a, b in two] == [("a", 249500), ("b", 250000)]


def test_pyomo_with_highs():
    pyo = pytest.importorskip("pyomo.environ")
    pytest.importorskip("highspy")
    m = pyo.ConcreteModel()
    m.x, m.y = pyo.Var(within=pyo.NonNegativeIntegers), pyo.Var(within=pyo.NonNegativeIntegers)
    m.one, m.two = pyo.Constraint(expr=2 * m.x + m.y <= 11), pyo.Constraint(expr=m.x + 3 * m.y <= 18)
    m.gain = pyo.Objective(expr=3 * m.x + 2 * m.y, sense=pyo.maximize)
    pyo.SolverFactory("appsi_highs").solve(m)
    assert pyo.value(m.gain) == pytest.approx(19)


def test_sklearn_finds_the_line():
    linear = pytest.importorskip("sklearn.linear_model")
    fit = linear.LinearRegression().fit([[0], [1], [2], [3]], [1, 3, 5, 7])
    assert fit.coef_[0] == pytest.approx(2) and fit.intercept_ == pytest.approx(1)


def test_statsforecast_repeats_the_season():
    pytest.importorskip("statsforecast")
    import numpy as np
    from statsforecast.models import AutoETS, SeasonalNaive

    past = np.array([10.0, 20.0, 30.0, 40.0] * 10)
    assert SeasonalNaive(season_length=4).forecast(y=past, h=4)["mean"].tolist() == [10, 20, 30, 40]
    assert AutoETS(season_length=4).forecast(y=past, h=4)["mean"] == pytest.approx([10, 20, 30, 40], abs=1)


def test_torch_descends_to_the_minimum():
    torch = pytest.importorskip("torch")
    x = torch.tensor(5.0, requires_grad=True)
    for _ in range(200):
        ((x - 2) ** 2).backward()
        with torch.no_grad():
            x -= 0.1 * x.grad
            x.grad.zero_()
    assert x.item() == pytest.approx(2, abs=1e-4)


def test_geopandas_measures_an_area_on_the_ground():
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import box

    # A tenth of a degree each way near Berlin, in the projection made for it.
    found = gpd.GeoSeries([box(13.4, 52.5, 13.5, 52.6)], crs="EPSG:4326").to_crs("EPSG:25833").area[0] / 1e6
    assert found == pytest.approx(111.3 * 0.1 * 111.3 * 0.1 * math.cos(math.radians(52.55)), rel=0.01)


def test_osmnx_measures_a_road_without_the_network():
    pytest.importorskip("osmnx")
    from osmnx import distance

    assert distance.great_circle(52.0, 13.0, 53.0, 13.0) == pytest.approx(111_195, rel=1e-3)


def test_rasterio_writes_and_reads_a_grid(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    import numpy as np
    from rasterio.transform import from_origin

    grid = np.arange(12, dtype="float32").reshape(3, 4)
    with rasterio.open(tmp_path / "g.tif", "w", driver="GTiff", height=3, width=4, count=1, dtype="float32", crs="EPSG:4326", transform=from_origin(10, 50, 0.5, 0.5)) as out:
        out.write(grid, 1)
    with rasterio.open(tmp_path / "g.tif") as back:
        assert (back.read(1) == grid).all() and [v[0] for v in back.sample([(10.75, 49.25)])] == [5]


def test_sumo_drives_a_car_down_a_road(tmp_path):
    sumo = pytest.importorskip("libsumo")
    import subprocess

    convert = pytest.importorskip("sumo").SUMO_HOME + "/bin/netconvert"
    (tmp_path / "n.xml").write_text('<nodes><node id="a" x="0" y="0"/><node id="b" x="1000" y="0"/></nodes>')
    (tmp_path / "e.xml").write_text('<edges><edge id="ab" from="a" to="b" numLanes="1" speed="20"/></edges>')
    subprocess.run([convert, "-n", str(tmp_path / "n.xml"), "-e", str(tmp_path / "e.xml"), "-o", str(tmp_path / "net.xml")], check=True, capture_output=True, timeout=60)
    (tmp_path / "r.xml").write_text('<routes><vType id="car" maxSpeed="20" sigma="0"/><route id="r" edges="ab"/><vehicle id="v" type="car" route="r" depart="0"/></routes>')
    sumo.start(["sumo", "-n", str(tmp_path / "net.xml"), "-r", str(tmp_path / "r.xml"), "--no-step-log", "true"])
    while sumo.simulation.getMinExpectedNumber():
        sumo.simulationStep()
    seconds = sumo.simulation.getTime()
    sumo.close()
    # A kilometer at 20 m/s is 50 seconds, and it has to speed up first.
    assert 50 <= seconds <= 65
