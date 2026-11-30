"""Every red-team test in one list. The app, the negative controls, and the GitHub checks all use it."""
from . import (redteam, redteam_rt09, redteam_rt10, redteam_rt11, redteam_rt12, redteam_rt13, redteam_rt17,
               redteam_rt18, redteam_rt19)

ALL_TESTS = {**redteam.RUNNERS, 'rt-09': redteam_rt09.run_rt09, 'rt-10': redteam_rt10.run_rt10,
             'rt-11': redteam_rt11.run_rt11, 'rt-12': redteam_rt12.run_rt12, 'rt-13': redteam_rt13.run_rt13, 'rt-14': redteam.run_rt14, 'rt-15': redteam.run_rt15,
             'rt-17': redteam_rt17.run_rt17, 'rt-18': redteam_rt18.run_rt18, 'rt-19': redteam_rt19.run_rt19}

# These change things for the whole app while they run (RT-12 swaps its data and sign-in settings; RT-13 watches
# every file and network call). RT-18 checks the computer's installed packages. None of them run on the live site.
LOCAL_ONLY = ('rt-12', 'rt-13', 'rt-18')
