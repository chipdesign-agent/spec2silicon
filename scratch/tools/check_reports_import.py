from app.workflow.unified.reports import SubResourceView

print(SubResourceView(kind="coverage", availability="NOT_PUBLISHED", reason="x").model_dump())
try:
    SubResourceView(kind="coverage", availability="NOT_PUBLISHED", reason=None)
except Exception as exc:
    print("rejected:", type(exc).__name__)
