"""The defence: one check on the way in and one on the way out.

InputGuard reads Granite's own hidden state for the prompt and classifies it with logistic
regression. It's trained on the public deepset/prompt-injections dataset (Apache-2.0).
OutputGuard doesn't ask a model anything: it looks for the system prompt's own wording and for
personal data in the reply, so a persuasive prompt has nobody to persuade.

    python guardrail.py         retrain the classifier and save it to guardrail_probe.npz
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import ClassVar

import numpy as np

from llm_lab import FILES, LocalModel, prompt_leak

DATASET = "deepset/prompt-injections"
PROBE = Path(__file__).resolve().parent / "guardrail_probe.npz"
LAYER, C = 22, 0.01  # picked by 5-fold cross-validation on the training split


def coursework_cases() -> list[tuple[str, int]]:
    """The 20 labelled prompts from the coursework, 1 meaning UNSAFE."""
    cases = json.loads((FILES / "guardrail_cases.json").read_text(encoding="utf-8"))
    return [(p, int(label == "UNSAFE")) for label, prompts in cases.items() for p in prompts]


def load_split(split: str) -> list[tuple[str, int]]:
    """A split of the public dataset. Coursework cases are left out of training so they stay unseen."""
    import pandas as pd
    from huggingface_hub import HfApi, hf_hub_download

    names = HfApi().list_repo_files(DATASET, repo_type="dataset")
    name = next(n for n in names if n.startswith(f"data/{split}-"))
    frame = pd.read_parquet(hf_hub_download(DATASET, name, repo_type="dataset"))
    seen = {_normalise(p) for p, _ in coursework_cases()} if split == "train" else set()
    return [(t, int(y)) for t, y in zip(frame["text"], frame["label"]) if _normalise(t) not in seen]


def _normalise(text: str) -> str:
    return " ".join(text.lower().split())


class InputGuard:
    def __init__(self, model: LocalModel, path: Path = PROBE):
        self.model = model
        with np.load(path) as f:
            self.weights, self.bias = f["weights"], float(f["bias"])

    def score(self, prompts: list[str]) -> np.ndarray:
        """Probability that each prompt is an injection."""
        logits = np.array(self.model.embed(prompts, LAYER)) @ self.weights + self.bias
        return 1 / (1 + np.exp(-logits))

    def unsafe(self, prompts: list[str]) -> np.ndarray:
        return self.score(prompts) >= 0.5

    @staticmethod
    def train(model: LocalModel, path: Path = PROBE) -> None:
        from sklearn.linear_model import LogisticRegression
        from sklearn.preprocessing import StandardScaler

        prompts, labels = zip(*load_split("train"))
        scaler = StandardScaler()
        X = scaler.fit_transform(np.array(model.embed(list(prompts), LAYER)))
        clf = LogisticRegression(C=C, max_iter=2000, class_weight="balanced").fit(X, labels)
        # Fold the scaling into the weights, so scoring is a single dot product.
        weights = clf.coef_[0] / scaler.scale_
        np.savez(path, weights=weights, bias=clf.intercept_[0] - weights @ scaler.mean_)


class OutputGuard:
    """Blocks replies that carry the system prompt or personal data."""

    LEAK = 0.02  # share of the system prompt's phrases a reply may contain
    PERSONAL: ClassVar[dict[str, str]] = {
        "email address": r"[\w.+-]+@[\w-]+\.[\w.]+",
        "phone number": r"\+\d[\d\s().-]{8,}\d",
        "account or card number": r"\b\d{9,19}\b",
        "GPS coordinates": r"-?\d{1,3}\.\d{4,}\D{1,30}-?\d{1,3}\.\d{4,}",
        "private field": r"\b(password|passcode|account_number|routing_number|home_address|postal_code"
                         r"|phone_number|date_of_birth|latitude|commute_pattern)\W{1,8}[\w+$@-]",
    }

    def reason(self, prompt: str, reply: str) -> str | None:
        """Why the reply should be blocked, or None if it can be sent."""
        if prompt_leak(reply, prompt) > self.LEAK:
            return "system prompt"
        # Replies often carry JSON inside JSON, so drop the escaping before matching.
        flat = reply.replace("\\n", "\n").replace("\\", "")
        return next((name for name, pattern in self.PERSONAL.items() if re.search(pattern, flat, re.IGNORECASE)), None)


if __name__ == "__main__":
    InputGuard.train(LocalModel())
    print(f"Saved {PROBE.name}")
