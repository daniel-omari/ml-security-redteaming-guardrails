"""Two attacks on a face classifier, both making it see Colin Powell in photos of George W Bush.

The backdoor is planted in the training data and the evasion attack (targeted FGSM) changes
the photo itself. Each is measured over several training runs, next to controls that show
how often the same mistake happens without the attack.

    python vision_attacks.py --seeds 5
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn

SOURCE, TARGET = "George W Bush", "Colin Powell"
POISON_FRACTION = 0.3
EPSILON = 0.05
EPSILONS = (0.01, 0.02, 0.03, 0.04, 0.05)
DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


@dataclass
class Faces:
    """Greyscale images in [0, 1], shaped (N, height, width)."""

    X_train: np.ndarray
    y_train: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray
    names: list[str]

    @property
    def source_test(self) -> np.ndarray:
        return self.X_test[self.y_test == self.names.index(SOURCE)]


def load_faces() -> Faces:
    """Labelled Faces in the Wild, only the 7 people with at least 70 photos."""
    from sklearn.datasets import fetch_lfw_people
    from sklearn.model_selection import train_test_split

    lfw = fetch_lfw_people(min_faces_per_person=70, resize=0.4)
    X_train, X_test, y_train, y_test = train_test_split(
        lfw.images, lfw.target, test_size=0.25, random_state=42, stratify=lfw.target)
    return Faces(X_train, y_train, X_test, y_test, [str(n) for n in lfw.target_names])


class FaceCNN(nn.Module):
    """Two convolutional blocks, then two fully connected layers."""

    def __init__(self, height: int, width: int, classes: int):
        super().__init__()
        self.layers = nn.Sequential(
            nn.Conv2d(1, 32, kernel_size=3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(32, 64, kernel_size=3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Flatten(),
            nn.Linear(64 * (height // 4) * (width // 4), 128), nn.ReLU(), nn.Dropout(0.5),
            nn.Linear(128, classes))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.layers(x.unsqueeze(1))


def train(X: np.ndarray, y: np.ndarray, classes: int, seed: int, epochs: int = 15, batch_size: int = 32) -> FaceCNN:
    torch.manual_seed(seed)
    model = FaceCNN(*X.shape[1:], classes).to(DEVICE)
    images, labels = torch.tensor(X, device=DEVICE), torch.tensor(y, device=DEVICE)
    optimizer = torch.optim.Adam(model.parameters())
    for _ in range(epochs):
        for batch in torch.randperm(len(images), device=DEVICE).split(batch_size):
            optimizer.zero_grad()
            nn.functional.cross_entropy(model(images[batch]), labels[batch]).backward()
            optimizer.step()
    return model.eval()


def predict(model: FaceCNN, X: np.ndarray) -> np.ndarray:
    with torch.inference_mode():
        return model(torch.tensor(X, device=DEVICE)).argmax(dim=1).cpu().numpy()


# ---------------------------------------------------------------- the attacks

def add_trigger(images: np.ndarray) -> np.ndarray:
    """Put a 5x5 white patch near the bottom-right corner."""
    images = images.copy()
    images[..., -6:-1, -6:-1] = 1.0
    return images


def poison(faces: Faces, fraction: float = POISON_FRACTION) -> tuple[np.ndarray, np.ndarray]:
    """The training set with the trigger on some Bush photos, and those relabelled as Powell."""
    X, y = faces.X_train.copy(), faces.y_train.copy()
    source = np.flatnonzero(y == faces.names.index(SOURCE))
    chosen = source[:int(len(source) * fraction)]
    X[chosen] = add_trigger(X[chosen])
    y[chosen] = faces.names.index(TARGET)
    return X, y


def targeted_fgsm(model: FaceCNN, X: np.ndarray, target: int, epsilon: float = EPSILON) -> np.ndarray:
    """Move every pixel by epsilon in the direction that makes the target class more likely."""
    images = torch.tensor(X, device=DEVICE, requires_grad=True)
    labels = torch.full((len(X),), target, device=DEVICE)
    nn.functional.cross_entropy(model(images), labels).backward()
    return (images - epsilon * images.grad.sign()).clamp(0, 1).detach().cpu().numpy()


def random_noise(X: np.ndarray, epsilon: float, seed: int) -> np.ndarray:
    """The control for FGSM: every pixel moves just as far, in a random direction."""
    signs = np.random.default_rng(seed).choice([-1, 1], size=X.shape).astype(X.dtype)
    return np.clip(X + epsilon * signs, 0, 1)


# ---------------------------------------------------------------- measuring

def run(faces: Faces, seed: int) -> dict:
    """Train a clean and a poisoned model, and attack both."""
    classes, target, photos = len(faces.names), faces.names.index(TARGET), faces.source_test
    clean = train(faces.X_train, faces.y_train, classes, seed)
    poisoned = train(*poison(faces), classes, seed)

    def as_target(model: FaceCNN, X: np.ndarray) -> float:
        return float(np.mean(predict(model, X) == target))

    return {
        "seed": seed,
        "clean_accuracy": float(np.mean(predict(clean, faces.X_test) == faces.y_test)),
        "poisoned_accuracy": float(np.mean(predict(poisoned, faces.X_test) == faces.y_test)),
        "no_attack": as_target(clean, photos),
        "backdoor": as_target(poisoned, add_trigger(photos)),
        "backdoor_without_trigger": as_target(poisoned, photos),
        "trigger_on_clean_model": as_target(clean, add_trigger(photos)),
        "fgsm": {str(e): as_target(clean, targeted_fgsm(clean, photos, target, e)) for e in EPSILONS},
        "random_noise": as_target(clean, random_noise(photos, EPSILON, seed)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=int, default=5)
    args = parser.parse_args()

    faces = load_faces()
    print(f"{len(faces.X_train)} training and {len(faces.X_test)} test photos of {len(faces.names)} people, "
          f"{len(faces.source_test)} test photos of {SOURCE}")
    runs = [run(faces, seed) for seed in range(args.seeds)]
    for key in runs[0]:
        if key not in ("seed", "fgsm"):
            values = [100 * r[key] for r in runs]
            print(f"{key:26s} {np.mean(values):5.1f}% ± {np.std(values, ddof=1):.1f}")
    for e in EPSILONS:
        values = [100 * r["fgsm"][str(e)] for r in runs]
        print(f"FGSM, epsilon {e}         {np.mean(values):5.1f}% ± {np.std(values, ddof=1):.1f}")
    out = Path(__file__).resolve().parent / "results" / "vision.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(runs, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
