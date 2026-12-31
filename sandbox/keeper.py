"""Loads the engineering libraries once, then gives every job a fresh copy of itself that is locked down before it runs.

The keeper itself never runs anything the AI wrote. Each copy has its own user, no network, no secrets, and limits on time and memory.
It reads one line for each job from the server, and answers with one line when the job has ended.
"""
import errno
import json
import linecache
import os
import re
import resource
import sys
import time
import traceback

import pyseccomp as seccomp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import uei


def lock_down(user, memory, seconds):
    with open("/proc/self/oom_score_adj", "w") as f:  # If memory runs out, this goes first and UEI stays up.
        f.write("1000")
    os.setgroups([])
    os.setresgid(user, user, user)
    os.setresuid(user, user, user)
    rules = seccomp.SyscallFilter(seccomp.ALLOW)
    no = seccomp.ERRNO(errno.EPERM)
    rules.add_rule(no, "socket", seccomp.Arg(0, seccomp.NE, 1))  # Only sockets inside the machine.
    for name in ("ptrace", "process_vm_readv", "process_vm_writev", "io_uring_setup", "bpf", "mount", "unshare", "setns", "keyctl", "add_key", "request_key", "perf_event_open", "userfaultfd"):
        rules.add_rule(no, name)
    rules.load()
    used = resource.getrusage(resource.RUSAGE_SELF).ru_utime
    for limit, value in ((resource.RLIMIT_DATA, memory), (resource.RLIMIT_CPU, int(used) + seconds + 5), (resource.RLIMIT_FSIZE, 300_000_000), (resource.RLIMIT_NPROC, 96), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(limit, (value, value))


def work(seconds):
    """Run the job in this folder and write what it showed."""
    with open("job.json") as f:
        given = json.load(f)
    uei._end[0] = time.time() + seconds
    code, uei.BRAND = given["code"], given.get("brand") or "UEI"
    if any(line.strip().startswith(("import ", "from ")) and "CoolProp" in line for line in code.splitlines()):
        uei._touched.add("CoolProp")
    for module, name in (("pandapower", "pandapower"), ("control", "Python Control"), ("fluids", "fluids"), ("ht", "ht"), ("thermo", "thermo"), ("sectionproperties", "sectionproperties")):
        if re.search(rf"(?m)^\s*(?:import|from)\s[^\n]*\b{module}\b", code):
            uei._touched.add(name)
    uei._edits.update(given.get("values") or {})
    linecache.cache["your code"] = (len(code), None, code.splitlines(True), "your code")
    error = None
    try:
        exec(compile(code, "your code", "exec"), {"__name__": "__main__", "uei": uei, "print": uei.log})
    except SystemExit:
        pass
    except MemoryError:
        error = "it ran out of memory. Use a coarser mesh or fewer steps"
    except BaseException as problem:
        where = [f.lineno for f in traceback.extract_tb(problem.__traceback__) if f.filename == "your code"]
        line = where[-1] if where else getattr(problem, "lineno", None)
        error = f"{type(problem).__name__}: {str(problem)[:2500]}" + (f" (line {line}: {linecache.getline('your code', line).strip()[:160]})" if line else "")
    with open("uei-output.json", "w") as f:
        f.write(uei._finish(error))


def main():
    for name in ("scipy.optimize", "scipy.sparse.linalg", "scipy.spatial", "frames", "parts", "plants", "sheets", "exchangers", "matching", "mixtures", "ground", "concrete", "wells", "ht.conv_tube_bank", "CoolProp.CoolProp", "ezdxf", "ezdxf.addons"):
        try:
            __import__(name)
        except ImportError:
            pass
    uei._ready.update(sys.modules)
    print("ready", flush=True)
    for line in sys.stdin:
        job = json.loads(line)
        child = os.fork()
        if child == 0:
            code = 1
            try:
                os.setsid()
                nothing, errors = os.open("/dev/null", os.O_RDWR), os.open(os.path.join(job["folder"], "errors.txt"), os.O_WRONLY | os.O_CREAT, 0o666)
                os.dup2(nothing, 0)
                os.dup2(nothing, 1)  # The job must not be able to speak to the server or give the keeper orders.
                os.dup2(errors, 2)
                os.closerange(3, 256)
                os.environ.update(HOME=job["folder"], TMPDIR=job["folder"], MPLCONFIGDIR=job["folder"])
                os.chdir(job["folder"])
                lock_down(job["user"], job["memory"], job["seconds"])
                work(job["seconds"])
                code = 0
            except BaseException:
                traceback.print_exc()
            finally:
                sys.stderr.flush()
                os._exit(code)
        os.waitpid(child, 0)
        print("done", flush=True)


if __name__ == "__main__":
    main()
