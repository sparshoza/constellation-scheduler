"""Fixed synthetic parameters shared by the planner and the services around it."""

VALUE_BY_PRIORITY = {1: 1, 2: 2, 3: 4, 4: 7, 5: 10}
DEFAULT_MAX_OFF_NADIR_DEG = 30.0
MIN_SUN_ELEVATION_DEG = 10.0
COLLECTION_S = 15.0
SETTLE_S = 10.0
SLEW_RATE_DEG_S = 1.5
MAX_PER_REV = 6
FROZEN_WINDOW_S = 3600.0
COARSE_STEP_S = 30.0
REFINE_STEP_S = 1.0
CANDIDATE_SPACING_S = 20.0
MAX_CANDIDATES_PER_PASS = 5
HORIZON_H = 72
PRESET_SPAN_H = 96
PRESET_ORDER_COUNT = 200
PRESET_SEED = 20261203
VALUE_SCALE = 2
MOVE_PENALTY = 1
LIVE_TIME_LIMIT_S = 5.0
# Live plans (pipeline.plan) skip the CP-SAT model when the problem is bigger than these, or when
# preparing it already took LIVE_BUILD_BUDGET_S, and keep the greedy fallback (status TOO_LARGE).
# The preset scenario needs about 6,000 opportunities and 60,000 candidate pairs.
LIVE_MAX_OPPORTUNITIES = 25_000
LIVE_MAX_PAIR_CANDIDATES = 150_000
LIVE_BUILD_BUDGET_S = 2.0
BENCH_TIME_LIMIT_S = 30.0
SOLVER_SEED = 7
RUSH_LOOKAHEAD_H = 12
RUSH_CONFIRM_TIME_LIMIT_S = 1.0
RUSH_TARGETED_PAD_S = 600.0
RUSH_FREEZE_MARGIN_S = 600.0
SANDBOX_TTL_H = 6
MAX_ORDERS_PER_SANDBOX = 300
MIN_RUN_INTERVAL_S = 2.0
MAX_LIVE_SANDBOXES = 500
# An unassigned SUBMITTED order whose window runs past the plan horizon stays SUBMITTED (True)
# or is rejected with a reason scoped to the planned part of its window (False).
DEFER_ORDERS_PAST_HORIZON = True
