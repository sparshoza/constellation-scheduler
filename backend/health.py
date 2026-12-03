from django.db import connection
from django.http import JsonResponse
from ortools import __version__ as ortools_version
from ortools.sat.python import cp_model


def _solve_probe() -> str:
    """Maximise x+y+z with x+y<=1 over booleans; the optimum is 2."""
    model = cp_model.CpModel()
    x, y, z = (model.new_bool_var(name) for name in "xyz")
    model.add(x + y <= 1)
    model.maximize(x + y + z)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    return solver.status_name(solver.solve(model))


def _db_ok() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone() == (1,)


def health(request):
    db = _db_ok()
    solver = _solve_probe()
    return JsonResponse(
        {"ok": db and solver == "OPTIMAL", "db": db, "solver": solver, "ortools": ortools_version}
    )
