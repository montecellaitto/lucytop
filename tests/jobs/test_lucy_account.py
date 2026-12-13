import os
import unittest
from unittest.mock import patch
import lucytop.jobs.account as lucy_account


class AccountTests(unittest.TestCase):
    def test_sudo_uses_original_account(self):
        uid=os.getuid()
        if not uid:
            self.skipTest("requires nonroot test account")
        user=lucy_account.pwd.getpwuid(uid)
        with patch.dict(os.environ,SUDO_UID=str(uid),HOME="/var/root"), \
                patch.object(os,"geteuid",return_value=0),patch.object(os,"initgroups") as groups, \
                patch.object(os,"setgid") as gid,patch.object(os,"setuid") as change:
            lucy_account.use_invoking_account()
            groups.assert_called_once_with(user.pw_name,user.pw_gid)
            gid.assert_called_once_with(user.pw_gid)
            change.assert_called_once_with(uid)
            self.assertEqual(os.environ["HOME"],user.pw_dir)
            self.assertNotIn("SUDO_UID",os.environ)
