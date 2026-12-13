"""Keep dashboard state and interactive shells under the original account."""
import os
import pwd


def use_invoking_account():
    if os.geteuid()!=0 or "SUDO_UID" not in os.environ:
        return
    user=pwd.getpwuid(int(os.environ["SUDO_UID"]))
    if user.pw_uid==0:
        return
    os.initgroups(user.pw_name,user.pw_gid)
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)
    os.environ.update(HOME=user.pw_dir,USER=user.pw_name,LOGNAME=user.pw_name,SHELL=user.pw_shell)
    for key in ("SUDO_UID","SUDO_GID","SUDO_USER","SUDO_COMMAND","TMPDIR","ZDOTDIR"):
        os.environ.pop(key,None)
