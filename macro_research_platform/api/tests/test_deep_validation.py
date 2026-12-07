"""Deep network early-stopping block (deep.validation_cut): rare events get positives to validate on."""
import numpy as np

from api.ml import deep_config
from api.ml.deep import validation_cut


def _labels():
    Y = np.zeros((100, 2))
    Y[10, 0] = Y[70, 0] = 1          # task 0: last positive before the default block
    Y[20, 1] = Y[95, 1] = 1          # task 1: one positive inside the default block
    return Y


def test_default_is_the_last_15_percent():
    assert validation_cut(_labels(), 0) == 85


def test_block_extends_back_until_each_task_has_positives():
    assert validation_cut(_labels(), 1) == 70        # task 0's positive at 70 now validates


def test_block_never_extends_past_the_floor():
    assert validation_cut(_labels(), 2) == 65


def test_tasks_without_training_positives_do_not_force_the_block():
    Y = np.zeros((100, 1))
    Y[90, 0] = 1                       # no positive before the block: nothing to require
    assert validation_cut(Y, 3) == 85


def test_option_is_off_by_default_and_out_of_existing_fingerprints():
    assert deep_config.PROFILES["expanded"].min_val_positives == 0
    assert deep_config.fingerprint(deep_config.PROFILES["expanded"]) == "63660395c106"
