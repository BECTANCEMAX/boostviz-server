"""Séparation des pistes avec Demucs (voix / mélodie / basse / batterie)."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import soundfile as sf

STEMS = ("vocals", "other", "bass", "drums")  # other = « mélodie »


def pick_device(pref: str) -> str:
    import torch

    if pref == "cpu":
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    if pref == "cuda":
        print("  ! CUDA demandé mais indisponible — repli sur CPU")
    return "cpu"


_MODELS: dict = {}   # modèles gardés en mémoire (le mode LIVE en enchaîne beaucoup)


def load_model(model_name: str, repo: Path | None = None):
    from demucs.pretrained import get_model

    key = (model_name, str(repo))
    if key not in _MODELS:
        m = get_model(model_name, repo=repo if repo and repo.exists() else None)
        m.eval()
        _MODELS[key] = m
    return _MODELS[key]


def separate(audio: np.ndarray, sr: int, out_dir: Path, model_name: str, device_pref: str,
             repo: Path | None = None, precision: str = "fp32", overlap: float = 0.25,
             shifts: int = 1) -> dict[str, np.ndarray]:
    """audio: (channels, samples) float32 @ sr. Résultat mis en cache dans out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cached = {s: out_dir / f"{s}.wav" for s in STEMS}
    if all(p.exists() for p in cached.values()):
        print("  ✓ pistes déjà séparées (cache)")
        return {s: sf.read(p, dtype="float32", always_2d=True)[0].T for s, p in cached.items()}

    import contextlib

    import torch
    from demucs.apply import apply_model

    device = pick_device(device_pref)
    model = load_model(model_name, repo)
    if device == "cuda":
        torch.backends.cudnn.benchmark = True          # noyaux les plus rapides pour la carte
        torch.backends.cuda.matmul.allow_tf32 = True   # Tensor Cores (RTX) en FP32
        torch.backends.cudnn.allow_tf32 = True
    if sr != model.samplerate:
        raise ValueError(f"Demucs attend {model.samplerate} Hz")
    print(f"  · Demucs {model_name} sur {device.upper()}"
          + (f" ({torch.cuda.get_device_name(0)})" if device == "cuda" else ""))

    wav = torch.from_numpy(audio.copy())
    if wav.shape[0] == 1:
        wav = wav.repeat(2, 1)
    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std
    t0 = time.time()
    amp = (torch.autocast("cuda", dtype=torch.float16) if device == "cuda" and precision == "fp16"
           else contextlib.nullcontext())
    with torch.no_grad(), amp:
        sources = apply_model(model, wav[None], device=device, shifts=shifts, split=True,
                              overlap=overlap, progress=False, num_workers=0)[0].float()
    sources = sources * std + mean
    print(f"  ✓ séparation terminée en {time.time() - t0:.0f}s")

    result = {}
    for name, src in zip(model.sources, sources):
        if name in STEMS:
            arr = src.cpu().numpy().astype(np.float32)
            sf.write(cached[name], arr.T, sr, subtype="FLOAT")
            result[name] = arr
    return result


def fix_808(stems: dict[str, np.ndarray], sr: int, cutoff: float = 110.0) -> tuple[dict, bool]:
    """Rap / trap : Demucs range souvent la 808 dans la batterie et laisse la basse vide.
    Si la piste basse est quasi muette par rapport aux graves de la batterie, on bascule
    les graves (< cutoff Hz) de la batterie dans la basse."""
    from scipy.signal import butter, sosfiltfilt

    sos = butter(4, cutoff, btype="low", fs=sr, output="sos")
    low = sosfiltfilt(sos, stems["drums"], axis=1).astype(np.float32)
    rms = lambda x: float(np.sqrt(np.mean(x ** 2)) + 1e-12)  # noqa: E731
    if rms(stems["bass"]) >= 0.2 * rms(low):
        return stems, False
    out = dict(stems)
    out["bass"] = stems["bass"] + low
    out["drums"] = stems["drums"] - low
    return out, True
