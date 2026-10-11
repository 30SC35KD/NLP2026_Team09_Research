# Genuine downstream diagnostic cases (P0-C hand-verified set)

Selected from the 15 records that satisfy *all* of: one contiguous reference edit, edit <= 3 lines, edit not in the file preamble, and the compiler line strictly **below** the edit within 8 lines. These are cases where the compiler reports a symptom at a later tactic than the one the reference repair touches, so they are the defensible core of the G2 phenomenon.

Each case states what was mutated, what the compiler blamed, and where the reference repair actually is.


## Case 1 — `lme` (split val), error 1 line(s) below the edit

- sample_id `193cede75c57024c` · group `0e15db2c36ead3ae` · source `herald` · file lines 28
- reference edit: incorrect lines 20–20 (1-based, inclusive)
- compiler diagnostic line: 22 (col 12)

```text
# incorrect proof, lines around the two locations
  18|   apply (countable_image_lt_image_Ioi f).mono
  19|   rintro x (hx : ¬ContinuousWithinAt f (Ioi x) x)
  20|   by_contra! H   <-- REFERENCE EDIT (fault)
  21|   contrapose! hx
  22|   refine tendsto_order.2 ⟨fun m hm => ?_, fun u hu => ?_⟩   <-- COMPILER ERROR LINE
  23|   · filter_upwards [@self_mem_nhdsWithin _ _ x (Ioi x)] with y hy using hm.trans_le
  24|       (hf (le_of_lt hy))
```

```text
# compiler message
Application type mismatch: In the application
  hx u
the argument
  u
has type
  β : Type u_4
but is expected to have type
  False : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 2 — `thme` (split val), error 1 line(s) below the edit

- sample_id `b63e9bdf8a39e3e3` · group `c2b96ba728c276fa` · source `herald` · file lines 25
- reference edit: incorrect lines 19–19 (1-based, inclusive)
- compiler diagnostic line: 21 (col 41)
- mutated identifier: `IsPreconnected.ordConnected` → reference `isPreconnected_iff_ordConnected`

```text
# incorrect proof, lines around the two locations
  17| theorem theorem_23107 {s : Set α} :
  18|     IsTotallyDisconnected s ↔ ∀ x ∈ s, ∀ y ∈ s, x < y → ∃ z ∉ s, z ∈ Ioo x y := by
  19|   simp only [IsTotallyDisconnected, IsPreconnected.ordConnected, ← not_nontrivial_iff,   <-- REFERENCE EDIT (fault)
  20|     nontrivial_iff_exists_lt, not_exists, not_and]
  21|   refine ⟨fun h x hx y hy hxy ↦ ?_, fun h t hts ht x hx y hy hxy ↦ ?_⟩   <-- COMPILER ERROR LINE
  22|   · simp_rw [← not_ordConnected_inter_Icc_iff hx hy]
  23|     exact fun hs ↦ h _ inter_subset_left hs _ ⟨hx, le_rfl, hxy.le⟩ _ ⟨hy, hxy.le, le_rfl⟩ hxy
```

```text
# compiler message
Application type mismatch: In the application
  h (s ∩ ?m.3232) inter_subset_left hs
the argument
  hs
has type
  (s ∩ Icc x y).OrdConnected : Prop
but is expected to have type
  IsPreconnected (s ∩ ?m.3232) : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 3 — `thme` (split val), error 1 line(s) below the edit

- sample_id `2106df33f9803ba4` · group `c2b96ba728c276fa` · source `herald` · file lines 25
- reference edit: incorrect lines 19–19 (1-based, inclusive)
- compiler diagnostic line: 21 (col 41)
- mutated identifier: `Set.OrdConnected.isPreconnected` → reference `isPreconnected_iff_ordConnected`

```text
# incorrect proof, lines around the two locations
  17| theorem theorem_23107 {s : Set α} :
  18|     IsTotallyDisconnected s ↔ ∀ x ∈ s, ∀ y ∈ s, x < y → ∃ z ∉ s, z ∈ Ioo x y := by
  19|   simp only [IsTotallyDisconnected, Set.OrdConnected.isPreconnected, ← not_nontrivial_iff,   <-- REFERENCE EDIT (fault)
  20|     nontrivial_iff_exists_lt, not_exists, not_and]
  21|   refine ⟨fun h x hx y hy hxy ↦ ?_, fun h t hts ht x hx y hy hxy ↦ ?_⟩   <-- COMPILER ERROR LINE
  22|   · simp_rw [← not_ordConnected_inter_Icc_iff hx hy]
  23|     exact fun hs ↦ h _ inter_subset_left hs _ ⟨hx, le_rfl, hxy.le⟩ _ ⟨hy, hxy.le, le_rfl⟩ hxy
```

```text
# compiler message
Application type mismatch: In the application
  h (s ∩ ?m.3328) inter_subset_left hs
the argument
  hs
has type
  (s ∩ Icc x y).OrdConnected : Prop
but is expected to have type
  IsPreconnected (s ∩ ?m.3328) : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 4 — `thme` (split val), error 3 line(s) below the edit

- sample_id `3bf69ca57917fbd4` · group `02cd5dbf78df9384` · source `herald` · file lines 27
- reference edit: incorrect lines 15–15 (1-based, inclusive)
- compiler diagnostic line: 19 (col 20)
- mutated identifier: `Bool.true_and` → reference `true_and`

```text
# incorrect proof, lines around the two locations
  13|     (Theory.fieldOfChar p).Model K ↔ CharP K p := by
  14|   simp only [Theory.fieldOfChar, Theory.model_union_iff,
  15|     (show (Theory.field.Model K) by infer_instance), Bool.true_and]   <-- REFERENCE EDIT (fault)
  16|   split_ifs with hp0 hp
  17|   · subst hp0
  18|     simp only [Theory.model_iff, Set.mem_image, Set.mem_setOf_eq, Sentence.Realize,
  19|       forall_exists_index, and_imp, forall_apply_eq_imp_iff₂, Formula.realize_not,   <-- COMPILER ERROR LINE
  20|       realize_eqZero, ← CharZero.charZero_iff_forall_prime_ne_zero]
  21|     exact ⟨fun _ => CharP.ofCharZero _, fun _ => CharP.charP_to_charZero K⟩
```

```text
# compiler message
failed to synthesize
  CharZero K

Hint: Additional diagnostic information may be available using the `set_option diagnostics true` command.
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 3 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 5 — `thme` (split val), error 3 line(s) below the edit

- sample_id `10f53220553502f3` · group `02cd5dbf78df9384` · source `herald` · file lines 27
- reference edit: incorrect lines 15–15 (1-based, inclusive)
- compiler diagnostic line: 19 (col 20)
- mutated identifier: `Bool.and_true` → reference `true_and`

```text
# incorrect proof, lines around the two locations
  13|     (Theory.fieldOfChar p).Model K ↔ CharP K p := by
  14|   simp only [Theory.fieldOfChar, Theory.model_union_iff,
  15|     (show (Theory.field.Model K) by infer_instance), Bool.and_true]   <-- REFERENCE EDIT (fault)
  16|   split_ifs with hp0 hp
  17|   · subst hp0
  18|     simp only [Theory.model_iff, Set.mem_image, Set.mem_setOf_eq, Sentence.Realize,
  19|       forall_exists_index, and_imp, forall_apply_eq_imp_iff₂, Formula.realize_not,   <-- COMPILER ERROR LINE
  20|       realize_eqZero, ← CharZero.charZero_iff_forall_prime_ne_zero]
  21|     exact ⟨fun _ => CharP.ofCharZero _, fun _ => CharP.charP_to_charZero K⟩
```

```text
# compiler message
failed to synthesize
  CharZero K

Hint: Additional diagnostic information may be available using the `set_option diagnostics true` command.
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 3 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 6 — `thme` (split val), error 5 line(s) below the edit

- sample_id `6805bfe1eb9e9c33` · group `7b971c1f9407dcc1` · source `herald` · file lines 30
- reference edit: incorrect lines 16–16 (1-based, inclusive)
- compiler diagnostic line: 22 (col 17)
- mutated identifier: `EReal.zero_mul` → reference `zero_mul`

```text
# incorrect proof, lines around the two locations
  14|     HasConstantSpeedOnWith f s 0 ↔ ∀ᵉ (x ∈ s) (y ∈ s), edist (f x) (f y) = 0 := by
  15|   dsimp [HasConstantSpeedOnWith]
  16|   simp only [EReal.zero_mul, ENNReal.ofReal_zero, ← eVariationOn.eq_zero_iff]   <-- REFERENCE EDIT (fault)
  17|   constructor
  18|   · by_contra!
  19|     obtain ⟨h, hfs⟩ := this
  20|     simp_rw [ne_eq, eVariationOn.eq_zero_iff] at hfs h
  21|     push_neg at hfs
  22|     obtain ⟨x, xs, y, ys, hxy⟩ := hfs   <-- COMPILER ERROR LINE
  23|     rcases le_total x y with (xy | yx)
  24|     · exact hxy (h xs ys x ⟨xs, le_rfl, xy⟩ y ⟨ys, xy, le_rfl⟩)
```

```text
# compiler message
Function expected at
  h xs ys
but this term has type
  eVariationOn f (s ∩ Icc x y) = ENNReal.ofReal (0 * (y - x))

Note: Expected a function because this term is being applied to the argument
  x
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 5 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 7 — `thme` (split val), error 1 line(s) below the edit

- sample_id `bd6117a4db783abb` · group `fc59ae8e4c66efa6` · source `numina_human` · file lines 44
- reference edit: incorrect lines 21–21 (1-based, inclusive)
- compiler diagnostic line: 23 (col 8)
- mutated identifier: `USize.add_eq_left` → reference `add_left_eq_self`

```text
# incorrect proof, lines around the two locations
  19|       have h₁ : m + 1 ≠ 1 := by simpa using h.1
  20|       have h₂ : m ^ 2 - m + 1 ≠ 1 := by
  21|         simp only [ne_eq, USize.add_eq_left]   <-- REFERENCE EDIT (fault)
  22|         convert_to m * (m - 1) ≠ 0
  23|         zify   <-- COMPILER ERROR LINE
  24|         rw [Int.ofNat_sub, Int.ofNat_sub]
  25|         · push_cast; ring_nf
```

```text
# compiler message
unsolved goals
case h.e'_1.a
n : ℕ
x✝ : n ∈ {n | Nat.Prime n ∧ ∃ m, n = m ^ 3 + 1}
hn : Nat.Prime n
m : ℕ
hm : n = m ^ 3 + 1
this : n = (m + 1) * (m ^ 2 - m + 1)
h : ¬m = 0 ∧ ¬m = 1
h₁ : m + 1 ≠ 1
⊢ 1 - ↑m + ↑m ^ 2 = 1 ↔ -↑m + ↑m ^ 2 = 0
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 8 — `thme` (split val), error 2 line(s) below the edit

- sample_id `cdb399b300f28c44` · group `8884909e0f5634ae` · source `numina_human` · file lines 16
- reference edit: incorrect lines 6–6 (1-based, inclusive)
- compiler diagnostic line: 9 (col 8)
- mutated identifier: `Bool.true_or` → reference `true_or`

```text
# incorrect proof, lines around the two locations
   4| theorem algebra_21264 (Navin Luka Ian rupee kuna pula dollar : ℝ) (h1 : Navin = 160 * rupee) (h2 : Luka = 25 * kuna) (h3 : Ian = 34 * pula) (h4 : 0 < dollar) (h5 : dollar = 32.35 * rupee) (h6 : dollar = 5.18 * kuna) (h7 : dollar = 6.95 * pula) : IsGreatest {8 * Navin, 8 * Luka, 8 * Ian} (8 * Navin) := by
   5|   constructor
   6|   simp only [Set.mem_insert_iff, mul_eq_mul_left_iff, OfNat.ofNat_ne_zero, or_false, Set.mem_singleton_iff, Bool.true_or]   <-- REFERENCE EDIT (fault)
   7|   -- Navin would earn the most by some computation, 
   8|   norm_num at h5
   9|   norm_num at h6   <-- COMPILER ERROR LINE
  10|   norm_num at h7
  11|   intro x xin
```

```text
# compiler message
tactic 'introN' failed, insufficient number of binders
case left
Navin Luka Ian rupee kuna pula dollar : ℝ
h1 : Navin = 160 * rupee
h2 : Luka = 25 * kuna
h3 : Ian = 34 * pula
h4 : 0 < dollar
h5 : dollar = 647 / 20 * rupee
h6 : dollar = 259 / 50 * kuna
h7 : dollar = 139 / 20 * pula
⊢ True ∨ Navin = Luka ∨ Navin = Ian
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 2 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 9 — `thme` (split val), error 2 line(s) below the edit

- sample_id `6e8580b8aec8bf45` · group `8884909e0f5634ae` · source `numina_human` · file lines 16
- reference edit: incorrect lines 6–6 (1-based, inclusive)
- compiler diagnostic line: 9 (col 8)
- mutated identifier: `Bool.or_true` → reference `true_or`

```text
# incorrect proof, lines around the two locations
   4| theorem algebra_21264 (Navin Luka Ian rupee kuna pula dollar : ℝ) (h1 : Navin = 160 * rupee) (h2 : Luka = 25 * kuna) (h3 : Ian = 34 * pula) (h4 : 0 < dollar) (h5 : dollar = 32.35 * rupee) (h6 : dollar = 5.18 * kuna) (h7 : dollar = 6.95 * pula) : IsGreatest {8 * Navin, 8 * Luka, 8 * Ian} (8 * Navin) := by
   5|   constructor
   6|   simp only [Set.mem_insert_iff, mul_eq_mul_left_iff, OfNat.ofNat_ne_zero, or_false, Set.mem_singleton_iff, Bool.or_true]   <-- REFERENCE EDIT (fault)
   7|   -- Navin would earn the most by some computation, 
   8|   norm_num at h5
   9|   norm_num at h6   <-- COMPILER ERROR LINE
  10|   norm_num at h7
  11|   intro x xin
```

```text
# compiler message
tactic 'introN' failed, insufficient number of binders
case left
Navin Luka Ian rupee kuna pula dollar : ℝ
h1 : Navin = 160 * rupee
h2 : Luka = 25 * kuna
h3 : Ian = 34 * pula
h4 : 0 < dollar
h5 : dollar = 647 / 20 * rupee
h6 : dollar = 259 / 50 * kuna
h7 : dollar = 139 / 20 * pula
⊢ True ∨ Navin = Luka ∨ Navin = Ian
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 2 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 10 — `thme` (split val), error 2 line(s) below the edit

- sample_id `b398d47bfec45288` · group `11f246cd57b02273` · source `numina_human` · file lines 39
- reference edit: incorrect lines 16–16 (1-based, inclusive)
- compiler diagnostic line: 19 (col 4)
- mutated identifier: `AddLECancellable.le_tsub_iff_right` → reference `tsub_le_iff_right`

```text
# incorrect proof, lines around the two locations
  14|   rcases hx with ⟨y, hy⟩
  15|   have yin : Real.cos y - 1 ∈ Set.Icc (-2) 0 := by
  16|     simp only [Set.mem_Icc, neg_le_sub_iff_le_add, AddLECancellable.le_tsub_iff_right, zero_add]   <-- REFERENCE EDIT (fault)
  17|     constructor
  18|     have le : -1 ≤ Real.cos y := by
  19|       exact Real.neg_one_le_cos y   <-- COMPILER ERROR LINE
  20|     linarith
  21|     exact Real.cos_le_one y
```

```text
# compiler message
type mismatch
  Real.cos_le_one y
has type
  Real.cos y ≤ 1 : Prop
but is expected to have type
  Real.cos y - 1 ≤ 0 : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 2 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 11 — `thme` (split val), error 2 line(s) below the edit

- sample_id `e164787f8bafe4ca` · group `11f246cd57b02273` · source `numina_human` · file lines 39
- reference edit: incorrect lines 16–16 (1-based, inclusive)
- compiler diagnostic line: 19 (col 4)
- mutated identifier: `IsCompl.le_right_iff` → reference `tsub_le_iff_right`

```text
# incorrect proof, lines around the two locations
  14|   rcases hx with ⟨y, hy⟩
  15|   have yin : Real.cos y - 1 ∈ Set.Icc (-2) 0 := by
  16|     simp only [Set.mem_Icc, neg_le_sub_iff_le_add, IsCompl.le_right_iff, zero_add]   <-- REFERENCE EDIT (fault)
  17|     constructor
  18|     have le : -1 ≤ Real.cos y := by
  19|       exact Real.neg_one_le_cos y   <-- COMPILER ERROR LINE
  20|     linarith
  21|     exact Real.cos_le_one y
```

```text
# compiler message
type mismatch
  Real.cos_le_one y
has type
  Real.cos y ≤ 1 : Prop
but is expected to have type
  Real.cos y - 1 ≤ 0 : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 2 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 12 — `thme` (split val), error 2 line(s) below the edit

- sample_id `8258b07146a41676` · group `11f246cd57b02273` · source `numina_human` · file lines 39
- reference edit: incorrect lines 16–16 (1-based, inclusive)
- compiler diagnostic line: 19 (col 4)
- mutated identifier: `Int.zero_add` → reference `zero_add`

```text
# incorrect proof, lines around the two locations
  14|   rcases hx with ⟨y, hy⟩
  15|   have yin : Real.cos y - 1 ∈ Set.Icc (-2) 0 := by
  16|     simp only [Set.mem_Icc, neg_le_sub_iff_le_add, tsub_le_iff_right, Int.zero_add]   <-- REFERENCE EDIT (fault)
  17|     constructor
  18|     have le : -1 ≤ Real.cos y := by
  19|       exact Real.neg_one_le_cos y   <-- COMPILER ERROR LINE
  20|     linarith
  21|     exact Real.cos_le_one y
```

```text
# compiler message
type mismatch
  Real.cos_le_one y
has type
  Real.cos y ≤ 1 : Prop
but is expected to have type
  Real.cos y ≤ 0 + 1 : Prop
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 2 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 13 — `thme` (split val), error 1 line(s) below the edit

- sample_id `76433a652cab7c65` · group `113ae5bca31872f7` · source `numina_human` · file lines 20
- reference edit: incorrect lines 12–12 (1-based, inclusive)
- compiler diagnostic line: 14 (col 4)
- mutated identifier: `Real.cos_sq'` → reference `cos_sq`

```text
# incorrect proof, lines around the two locations
  10|   convert h using 1 
  11|   rw [mul_comm 4 (c^2)]
  12|   rw [Real.cos_sq', cos_sq]   <-- REFERENCE EDIT (fault)
  13|   ring_nf 
  14|   congr 2   <-- COMPILER ERROR LINE
  15|   rw [add_assoc (a * c * 4 + a * c * cos (x * 2) * 4), add_assoc, 
  16|     add_right_inj (a * c * 4 + a * c * cos (x * 2) * 4)]
```

```text
# compiler message
tactic 'rewrite' failed, did not find instance of the pattern in the target expression
  a * c * 4 + a * c * cos (x * 2) * 4 + ?m.13717 = a * c * 4 + a * c * cos (x * 2) * 4 + ?m.13718
case h.e'_2.e_a.e_a
x a b c : ℝ
h : a * cos x ^ 2 * c * 8 + (a ^ 2 * cos x ^ 4 * 4 - cos x ^ 2 * b ^ 2 * 4) + c ^ 2 * 4 = 0
⊢ a * c * 4 + (a * c * cos (x * 2) * 4 + (a ^ 2 * 2 - a ^ 2 * sin (x * 2) ^ 2 + a ^ 2 * cos (x * 2) * 2)) =
    a * c * 4 + a * c * cos (x * 2) * 4 + a ^ 2 * cos x ^ 4 * 4
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 14 — `tme` (split val), error 1 line(s) below the edit

- sample_id `26095061effac529` · group `87b514c4c89888a0` · source `herald` · file lines 23
- reference edit: incorrect lines 17–17 (1-based, inclusive)
- compiler diagnostic line: 19 (col 52)

```text
# incorrect proof, lines around the two locations
  15|   · simp only [hx, zero_add, ne_eq] at hxy
  16|     simp [hx, hxy]
  17|   simp_rw [intDegree_add hxy, ←   <-- REFERENCE EDIT (fault)
  18|     natDegree_num_mul_right_sub_natDegree_denom_mul_left_eq_intDegree hx y.denom_ne_zero,
  19|     mul_comm y.denom, ←   <-- COMPILER ERROR LINE
  20|     natDegree_num_mul_right_sub_natDegree_denom_mul_left_eq_intDegree hy x.denom_ne_zero,
  21|     le_max_iff, sub_le_sub_iff_right, Int.ofNat_le, sub_le_sub_iff_right, Int.ofNat_le, ←
```

```text
# compiler message
simp made no progress
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.


## Case 15 — `tme` (split test), error 1 line(s) below the edit

- sample_id `a9f69547d2ecd0be` · group `3caa4c0a6fd7f5fd` · source `numina_human` · file lines 27
- reference edit: incorrect lines 23–24 (1-based, inclusive)
- compiler diagnostic line: 26 (col 0)

```text
# incorrect proof, lines around the two locations
  21|   -- First, prove that C 78 2 = 3003
  22|   simp [C, Nat.choose_succ_succ, Nat.choose_succ_succ, Nat.choose_succ_succ, Nat.choose_succ_succ]
  23|   linarith   <-- REFERENCE EDIT (fault)
  24|   cases    <-- REFERENCE EDIT (fault)
  25|   
  26|    <-- COMPILER ERROR LINE
  27| 
```

```text
# compiler message
unexpected end of input
```

**Verification.** The 1-based diagnostic line lands on the text above marked `COMPILER ERROR LINE`, and the reference repair is 1 line(s) away at the `REFERENCE EDIT` marker. A model that edits the reported line therefore edits the wrong place.

