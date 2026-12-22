from inspect_aster_physical import db, SpaceAdminStore
from app.scheduling.task_resources import TaskResourceService
from app.runtime.resource_guardian import ResourceGuardian, capacity_block
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import CommandRegistry, _spec
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

scope=SpaceAdminStore(db).resolve_workspace("local","p-6b93fd734cd9e014","p-6b93fd734cd9e014")
status=TaskResourceService(db).status(scope)
print("current",len(status.runtime_samples),"issues",len(status.recent_issues),"capacity",capacity_block(13312))
with db.connection() as con:
    print(db.fetch_all(con,"SELECT state,COUNT(*) AS n FROM platform_jobs GROUP BY state",()))
    print(db.fetch_all(con,"SELECT status,COUNT(*) AS n FROM platform_orfs_runs GROUP BY status",()))
if "--probe" in sys.argv:
    with TemporaryDirectory() as tmp:
        cid=Path(tmp)/"id"
        cmd=_spec("local.probe", "docker",fixed_args=("run","--rm","--pull=never","--network=none","--cpus=1","--memory=64m","--memory-swap=64m","--pids-limit=32","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",f"--cidfile={cid}","--entrypoint=timeout","cda-eda:phase12-orfs","18","python3","-c","import os,time,sys;time.sleep(6);pid=os.fork();x=bytearray(96*1024**2) if not pid else os.waitpid(pid,0);sys.exit(2 if pid and x[1] else 0)"),timeout=25)
        g=ResourceGuardian(ProcessExecutor(),cid,print,25)
        g.start()
        res=ProcessExecutor(CommandRegistry([cmd])).run("local.probe",timeout_s=25)
        print("exit",res.exit_code,res.stderr[:200])
        cause=g.finish(failed=res.exit_code!=0,timed_out=res.timed_out)
        assert g.latest["source"]=="cgroup_v2" and cause=="oom"
