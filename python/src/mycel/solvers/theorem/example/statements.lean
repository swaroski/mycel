/-! A small bank: money can be moved between two accounts, and never made or lost. -/

structure Bank where
  checking : Nat
  savings : Nat

/-- Moves `amount` to savings, and does nothing when there is not enough. -/
def save (b : Bank) (amount : Nat) : Bank :=
  if amount ≤ b.checking then ⟨b.checking - amount, b.savings + amount⟩ else b

def total (b : Bank) : Nat := b.checking + b.savings

/-- One order to save after the other. -/
def saveAll (b : Bank) : List Nat → Bank
  | [] => b
  | amount :: rest => saveAll (save b amount) rest

theorem save_keeps_total (b : Bank) (amount : Nat) : total (save b amount) = total b := sorry

theorem save_never_lowers_savings (b : Bank) (amount : Nat) : b.savings ≤ (save b amount).savings := sorry

theorem saving_nothing_changes_nothing (b : Bank) : save b 0 = b := sorry

theorem saveAll_keeps_total (orders : List Nat) (b : Bank) : total (saveAll b orders) = total b := sorry
