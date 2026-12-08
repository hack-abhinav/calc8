"""Acceptance demos, shared by the Python-model tests and the headless Logisim tests.
Each entry: name, keys, expected result display, remainder display, lamps.
The result display has five digits (a '.' follows a digit whose decimal point is lit); the
integer programs use the last three."""
DEMOS = [
    ("mul_12x9",      "1 2 * 9 =",        "  108", "   ", []),
    ("div_100by7",    "1 0 0 / 7 =",      "   14", "  2", []),
    ("add_overflow",  "2 0 0 + 1 0 0 =",  "     ", "   ", ["E"]),
    ("sub_negative",  "5 - 9 =",          "    4", "   ", ["-"]),
    ("cmp_less",      "3 7 = 5 2 =",      "     ", "   ", ["<"]),
    ("cmp_equal",     "4 4 = 4 4 =",      "     ", "   ", ["="]),
    ("cmp_greater",   "5 2 = 3 7 =",      "     ", "   ", [">"]),
    ("clear",         "1 2 * 9 = C",      "    0", "   ", []),
    ("add_25p17",     "2 5 + 1 7 =",      "   42", "   ", []),
    ("div_by_zero",   "5 / 0 =",          "     ", "   ", ["E"]),
    ("div_255by16",   "2 5 5 / 1 6 =",    "   15", " 15", []),
    ("div_rem_3dig",  "2 5 4 / 1 2 7 =",  "    2", "  0", []),
    ("div_rem_big",   "2 5 3 / 1 2 7 =",  "    1", "126", []),
    ("mul_overflow",  "1 6 * 1 6 =",      "     ", "   ", ["E"]),
    ("sub_zero",      "7 - 7 =",          "    0", "   ", []),
    ("entry_limit",   "2 5 6 =",          "     ", "   ", []),   # 256 is not accepted: shows 25
    ("new_after_res", "1 + 1 = 3 + 4 =",  "    7", "   ", []),
]
KEY_SPACING = 400
FIRST_KEY = 20

# Phase 1 calculator (programs/calc_phase1.asm): polled input, + and - only.
# x and / are ignored, and '=' straight after A does nothing (compare mode is Phase 2).
PHASE1_DEMOS = [
    ("p1_add",        "1 2 + 3 4 =",        "   46", "   ", []),
    ("p1_add_25p17",  "2 5 + 1 7 =",        "   42", "   ", []),
    ("p1_overflow",   "2 0 0 + 1 0 0 =",    "     ", "   ", ["E"]),
    ("p1_sub_neg",    "5 - 9 =",            "    4", "   ", ["-"]),
    ("p1_sub_neg3",   "9 9 - 1 0 0 =",      "    1", "   ", ["-"]),
    ("p1_sub_zero",   "7 - 7 =",            "    0", "   ", []),
    ("p1_max",        "2 5 5 + 0 =",        "  255", "   ", []),
    ("p1_zero_mid",   "1 0 5 + 0 =",        "  105", "   ", []),
    ("p1_clear_mid",  "4 5 + 6 C 7 + 8 =",  "   15", "   ", []),
    ("p1_new_calc",   "1 + 1 = 3 + 4 =",    "    7", "   ", []),
    ("p1_entry_limit", "2 5 6 =",           "   25", "   ", []),
    ("p1_ignored_ops", "1 2 * 9 = C",       "    0", "   ", []),
]

# Floating-point calculator (programs/calc_fp.asm, main circuit: FP pin = 1). Half precision
# keeps about 3-4 significant digits; the display shows the value rounded to them.
FP_DEMOS = [
    ("fp_add",          "2 . 5 + 1 . 2 5 =",   "  3.75", "   ", []),
    ("fp_mul",          "1 . 5 x 2 . 5 =",     "  3.75", "   ", []),
    ("fp_div",          "7 / 2 =",             "   3.5", "   ", []),
    ("fp_third",        "1 / 3 =",             " 0.333", "   ", []),
    ("fp_100by3",       "1 0 0 / 3 =",         "  33.3", "   ", []),
    ("fp_22by7",        "2 2 / 7 =",           "  3.14", "   ", []),
    ("fp_tenths",       "0 . 1 + 0 . 2 =",     "   0.3", "   ", []),
    ("fp_negative",     "1 - 2 . 5 =",         "   1.5", "   ", ["-"]),
    ("fp_whole",        "2 + 2 =",             "    4.", "   ", []),
    ("fp_zero",         "0 . 5 - 0 . 5 =",     "    0.", "   ", []),
    ("fp_big",          "2 0 0 x 3 0 0 =",     "60000.", "   ", []),
    ("fp_overflow",     "3 0 0 0 0 x 3 =",     "     ", "   ", ["E"]),
    ("fp_div_zero",     "5 / 0 =",             "     ", "   ", ["E"]),
    ("fp_cmp_greater",  "3 . 5 = 2 =",         "     ", "   ", [">"]),
    ("fp_cmp_equal",    "2 = 2 . 0 =",         "     ", "   ", ["="]),
    ("fp_cmp_less",     "0 . 5 = . 7 5 =",     "     ", "   ", ["<"]),
    ("fp_entry",        "1 2 . 3 4",           " 12.34", "   ", []),
    ("fp_small",        "0 . 0 0 0 1 2",       "0.0001", "   ", []),   # 4 digits after '.'
    ("fp_entry_round",  "1 2 3 4 5",           "12344.", "   ", []),   # 12345 is not a half
    ("fp_clear",        "1 2 . 3 4 C",         "    0.", "   ", []),
    ("fp_new_after_res", "1 . 5 x 2 . 5 = 4",  "    4.", "   ", []),
]
