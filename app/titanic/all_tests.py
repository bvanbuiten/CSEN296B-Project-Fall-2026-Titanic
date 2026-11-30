"""Every red-team test in one list. The app, the negative controls, and the GitHub checks all use it."""
from . import redteam, redteam_rt17, redteam_rt19

ALL_TESTS = {**redteam.RUNNERS, 'rt-14': redteam.run_rt14, 'rt-15': redteam.run_rt15,
             'rt-17': redteam_rt17.run_rt17, 'rt-19': redteam_rt19.run_rt19}
