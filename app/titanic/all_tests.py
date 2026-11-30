"""Every red-team test in one list. The app, the negative controls, and the GitHub checks all use it."""
from . import redteam, redteam_rt12, redteam_rt13, redteam_rt17, redteam_rt19

ALL_TESTS = {**redteam.RUNNERS, 'rt-12': redteam_rt12.run_rt12, 'rt-13': redteam_rt13.run_rt13, 'rt-14': redteam.run_rt14, 'rt-15': redteam.run_rt15,
             'rt-17': redteam_rt17.run_rt17, 'rt-19': redteam_rt19.run_rt19}

# These change things for the whole app while they run (RT-12 swaps its data and sign-in settings; RT-13 watches
# every file and network call), so they never run on the live site.
LOCAL_ONLY = ('rt-12', 'rt-13')
