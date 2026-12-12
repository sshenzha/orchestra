"""Workflows: named, versioned step graphs that reuse the case engine, pause for people and keep a record.

    store.py       SQLite: workflows, runs, step results, tasks (data/recourse.db)
    confidence.py  evidence grades and the step confidence rule
    actions.py     action registry: name -> async fn(ctx, inputs) -> ActionResult
    planner.py     rank workflows for a request; plan which steps run
    runner.py      run steps in dependency order, create tasks, resume on resolve
    api.py         FastAPI router (/api/workflows, /api/runs, /api/tasks)
"""
