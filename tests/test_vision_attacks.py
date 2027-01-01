"""The image attacks, on random pictures and an untrained network (no dataset needed)."""
import numpy as np
import pytest
import torch

import vision_attacks as va


@pytest.fixture
def faces():
    rng = np.random.default_rng(0)
    X, y = rng.random((40, 50, 37), dtype=np.float32), np.repeat([0, 1], 20)
    return va.Faces(X, y, X[:10], y[:10], [va.SOURCE, va.TARGET])


def test_the_trigger_changes_only_its_patch(faces):
    triggered = va.add_trigger(faces.X_test)
    changed = (triggered != faces.X_test).any(axis=0)
    assert changed.sum() == 25 and changed[-6:-1, -6:-1].all()


def test_poisoning_touches_the_right_share_of_source_photos_only(faces):
    X, y = va.poison(faces, fraction=0.3)
    moved = np.flatnonzero(y != faces.y_train)
    assert len(moved) == 6 and (faces.y_train[moved] == 0).all() and (y[moved] == 1).all()
    assert np.array_equal(np.delete(X, moved, axis=0), np.delete(faces.X_train, moved, axis=0))


def test_fgsm_stays_within_epsilon_and_moves_towards_the_target(faces):
    torch.manual_seed(0)
    model = va.FaceCNN(50, 37, 2).to(va.DEVICE).eval()
    attacked = va.targeted_fgsm(model, faces.X_test, target=1, epsilon=0.05)
    assert np.abs(attacked - faces.X_test).max() <= 0.05 + 1e-6
    assert attacked.min() >= 0 and attacked.max() <= 1

    def target_probability(X):
        with torch.inference_mode():
            return model(torch.tensor(X, device=va.DEVICE)).softmax(dim=1)[:, 1].mean().item()

    assert target_probability(attacked) > target_probability(faces.X_test)
