import Lean
open Lean

/-! Compares two compiled files, both called `Main`: what was to be proved, and
the proofs. Prints one line of JSON per theorem. It loads the files as data and
runs nothing that is in them. The path of the library comes first. -/

/-- The parts of a declaration that give it its meaning. -/
def parts (env : Environment) (c : ConstantInfo) : String × List Name × List Expr × List Name :=
  match c with
  | .defnInfo v => (s!"def {repr v.safety}", v.levelParams, [v.type, v.value], [])
  | .thmInfo v => ("theorem", v.levelParams, [v.type], [])
  | .opaqueInfo v => (s!"opaque {v.isUnsafe}", v.levelParams, [v.type, v.value], [])
  | .axiomInfo v => ("axiom", v.levelParams, [v.type], [])
  | .quotInfo v => ("quot", v.levelParams, [v.type], [])
  | .inductInfo v => (s!"inductive {v.numParams} {v.numIndices} {v.isUnsafe}", v.levelParams, [v.type], v.ctors ++ v.all)
  | .ctorInfo v => (s!"constructor {v.cidx} {v.numParams} {v.numFields}", v.levelParams, [v.type], [v.induct])
  | .recInfo v => (s!"recursor {v.numParams} {v.numIndices} {v.numMotives} {v.numMinors} {v.k}", v.levelParams, [v.type], (v.all.filter env.contains))

def origin (env : Environment) (n : Name) : Option Name :=
  (env.getModuleIdxFor? n).bind fun i => env.header.moduleNames[i.toNat]?

/-- The first name that does not mean the same in both, among all that `n` rests on. -/
partial def differs (question answer : Environment) (n : Name) : StateM NameSet (Option Name) := do
  if (← get).contains n then return none
  modify (·.insert n)
  match question.find? n, answer.find? n with
  | some a, some b =>
    let from_ := origin question n
    if from_ != origin answer n then return some n
    -- The same file of the library stands behind both.
    if from_ != some `Main then return none
    let (x, y) := (parts question a, parts answer b)
    if x.1 != y.1 || x.2.1 != y.2.1 || x.2.2.2 != y.2.2.2 || !(x.2.2.1 == y.2.2.1) then return some n
    for m in x.2.2.1.flatMap (·.getUsedConstants.toList) ++ x.2.2.2 do
      if let some bad ← differs question answer m then return some bad
    return none
  | _, _ => return some n

/-- Every axiom that a proof rests on. -/
partial def axioms (env : Environment) (n : Name) : StateM (NameSet × NameSet) Unit := do
  if (← get).1.contains n then return
  modify fun (seen, found) => (seen.insert n, found)
  match env.find? n with
  | none => modify fun (seen, found) => (seen, found.insert n)
  | some c =>
    if let .axiomInfo _ := c then modify fun (seen, found) => (seen, found.insert n)
    let inside := c.type.getUsedConstants ++ ((c.value? (allowOpaque := true)).map (·.getUsedConstants)).getD #[]
    let more := match c with | .inductInfo v => v.ctors.toArray | _ => #[]
    for m in inside ++ more do axioms env m

def isOpen (env : Environment) (n : Name) : Bool :=
  ((axioms env n).run ({}, {}) |>.run).2.2.contains ``sorryAx

def main (args : List String) : IO Unit := do
  let [library, question, answer] := args | throw (IO.userError "library, question, answer")
  let load (dir : String) : IO Environment := do
    searchPathRef.set [dir, library]
    importModules #[{ module := `Main }] {} (loadExts := false)
  let (question, answer) := (← load question, ← load answer)
  let some i := question.header.moduleNames.idxOf? `Main | throw (IO.userError "no module")
  for n in question.header.moduleData[i]!.constNames do
    let some (.thmInfo _) := question.find? n | continue
    if n.isInternalDetail then continue
    let isTheorem := match answer.find? n with | some (.thmInfo _) => true | _ => false
    let bad := (differs question answer n).run' {} |>.run
    let used := ((axioms answer n).run ({}, {}) |>.run).2.2.toArray.map toString
    -- An axiom that the asker wrote down is theirs to assume.
    let theirs := used.filter fun a => (origin question a.toName) == some `Main && match question.find? a.toName with | some (.axiomInfo _) => true | _ => false
    IO.println (Json.compress (Json.mkObj [("name", toJson (privateToUserName n).toString), ("open", toJson (isOpen question n)), ("there", toJson isTheorem), ("differs", toJson (bad.map toString)), ("axioms", toJson used), ("assumed", toJson theirs)]))
