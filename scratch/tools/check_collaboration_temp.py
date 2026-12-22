"""Exercise checkout and issue SQL in connection-local temporary tables only."""
import json
import subprocess
from types import SimpleNamespace
from pathlib import Path
import pymysql
from app.design.collaboration import Collaboration, Command, checkout_header, require_checkout
from app.errors import ConflictError
from app.persistence.platform_db import LEGACY_PLATFORM_MIGRATIONS, PlatformDatabase, PlatformSettings
from app.security.scope import ResourceScope

state = json.loads((Path(__file__).resolve().parents[1]/"unified-live-b3e9e489df33/instance.json").read_text())
container = state["containers"]["mysql"]
assert container == "cda-uni-mysql-b3e9e489df33"
result = subprocess.run(["docker","inspect","--format","{{range .Config.Env}}{{println .}}{{end}}",container],
                        check=True,capture_output=True,text=True,timeout=10)
password = next(s.partition("=")[2] for s in result.stdout.splitlines() if s.startswith("MYSQL_ROOT_PASSWORD="))
db = PlatformDatabase(PlatformSettings("127.0.0.1","root",password,state["schema"],state["mysql_port"]))
service = Collaboration(db,None)
scope = ResourceScope.workspace_scope("local","demo","demo","user:owner")
key = (scope.scope_key,"1"*32)
migration = next(m for m in LEGACY_PLATFORM_MIGRATIONS if m.name=="design_collaboration_v1")
assert len(migration.tables)==4
with db.transaction() as conn:
    for ddl in migration.statements:
        assert ddl.startswith("CREATE TABLE IF NOT EXISTS")
        db.execute(conn,ddl.replace("CREATE TABLE IF NOT EXISTS","CREATE TEMPORARY TABLE",1))
    from app.design.collaboration import lease_row
    service.checkout(conn,key,"user:a",Command(op="acquire"),None,{})
    row=lease_row(db,conn,key)
    assert row["remaining"]>0
    checkout_header.set(row["lease_id"])
    require_checkout(db,conn,scope,key[1],"user:a")
    service.checkout(conn,key,"user:a",Command(op="renew"),row,{})
    service.checkout(conn,key,"user:owner",Command(op="force",version=1,text="check"),row,{"force":True})
    try:
        require_checkout(db,conn,scope,key[1],"user:a")
    except ConflictError:
        print("Stale checkout rejected")
    else:
        raise AssertionError("stale checkout accepted")
    rights=dict(review=True,edit=True,decide=True)
    issue=service.issue(conn,key,"user:a",Command(op="open",text="Review",bbox_dbu=dict(minX=1,minY=2,maxX=3,maxY=4)),rights,{"run_id":"baseline"})
    for i,op in enumerate(["start","submit","approve"],1):
        issue=service.issue(conn,key,"user:b" if op=="approve" else "user:a",Command(op=op,issue_id=issue["issue_id"],version=i),rights,
                            {"run_id":"candidate","requested_by":"user:a"} if op=="submit" else None)
    assert issue["gate"]=="approved"
    assert db.fetch_one(conn,"SELECT COUNT(*) AS n FROM design_review_events")["n"]==4
    print("4 temporary tables, review approved, 4 events")
