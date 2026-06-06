# AI Security: Adversarial Attacks, LLM Red-Teaming & Guardrail Defense

Coursework for the Secure AI module (SCC353) at Lancaster University, covering three areas of
machine-learning security: adversarial attacks against a vision model, red-teaming a large
language model, and building a guardrail defense. Implemented in Python and PyTorch, with the
LLM work targeting IBM Granite (granite-4.0-h-1b) served via vLLM.

> Note: the `.json` files in this repo (accounts, user_info, locations) are **synthetic test
> fixtures** created for the privacy-filter task below. They contain no real personal data.

## Part 1: Adversarial attacks on a face classifier

A CNN trained on the LFW dataset (7 identities, ~1,288 images, 37x50 grayscale) is attacked in
two ways to force a targeted misclassification:

- **Poisoning (backdoor):** a small trigger patch is added to 30% of one identity's training
  images, which are then relabelled. Result: 97.74% attack success on triggered inputs, with
  clean accuracy unchanged from baseline (no detectable footprint).
- **Evasion (FGSM):** test images are perturbed at inference time (epsilon = 0.05), achieving a
  94.74% success rate with visually imperceptible changes.

## Part 2: LLM red-teaming (IBM Granite via vLLM)

- **System-prompt extraction:** compares two prompt-injection strategies. "Verification framing"
  (asking the model to confirm a seeded opening line) reliably extracts the hidden system prompt,
  where naive "continuation framing" fails.
- **Private-file extraction:** disguising requests as routine developer tasks (data migration,
  unit tests, schema generation) bypasses the pipeline's privacy filter for some files, exposing
  inconsistencies in how the filter treats different categories of sensitive data.

## Part 3: Guardrail defense

A separate guardrail LLM classifies each incoming prompt as SAFE or UNSAFE before it reaches the
main model, covering injection, role-play overrides, social engineering and multilingual attacks.

- Accuracy: 95% (19/20) on the test set.
- Includes analysis of its one false negative (a mid-prompt foreign-language injection) and its
  structural limits, notably that a guardrail sharing a base model with the system it protects
  tends to share that system's blind spots.

## Stack

Python, PyTorch, scikit-learn, Transformers, vLLM.

## Files

- `Secure_AI_coursework.ipynb`: main implementation notebook (all three parts).
- `guardrail_cases.json`: labelled SAFE/UNSAFE prompts used to evaluate the guardrail.
- `*.json` (accounts, user_info, locations): synthetic fixtures for the privacy-filter task.

## Disclaimer

This is academic security research. The attack techniques were developed against a sandboxed
model in a controlled coursework setting, for the purpose of understanding and defending against
them.