"""Local Wav2Lip adapter for the avatar service's MP4 chunk contract."""
from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import wave

ROOT = Path(__file__).resolve().parents[2] / 'icon'
REPO = ROOT / '.runtime' / 'LiveTalking'
REPO_REVISION = '60647d8fc2aec699d25c4a08ff21631c45fd68c4'
WEIGHTS = ROOT / '.runtime' / 'assets' / 'livetalking' / 'wav2lip256.pth'
SHA256 = 'b22d7ac86295df667644b17254dc71250c2600b89e20403e90e58812450bc173'
# Normalized coordinates in the idle video's portrait coordinate space.
FACE_BOXES = {
    'xiaoqing': (0.27, 0.16, 0.81, 0.64),
    'xiaoye': (0.32, 0.12, 0.76, 0.54),
    'xiaorou': (0.28, 0.12, 0.76, 0.55),
    'zian': (0.22, 0.14, 0.78, 0.66),
    'bohan': (0.22, 0.14, 0.78, 0.66),
    'chengyuan': (0.22, 0.14, 0.78, 0.66),
}
_LOCK = threading.RLock()


def _validate_livetalking_repo():
    try:
        revision = subprocess.run(
            ['git', '-C', str(REPO), 'rev-parse', '--verify', 'HEAD'],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        changes = subprocess.run(
            ['git', '-C', str(REPO), 'status', '--porcelain', '--untracked-files=all'],
            check=True, capture_output=True, text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f'Cannot verify LiveTalking clone: {REPO}') from exc
    if revision != REPO_REVISION:
        raise RuntimeError(f'LiveTalking revision mismatch: expected {REPO_REVISION}, got {revision}')
    if changes.strip():
        raise RuntimeError('LiveTalking clone has tracked or untracked changes')


def _read_wav(data):
    message = 'audio must be nonempty 24 kHz mono 16-bit PCM WAV'
    try:
        with wave.open(io.BytesIO(data), 'rb') as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 24000, 'NONE') or not wav.getnframes():
                raise ValueError(message)
            count = wav.getnframes()
            samples = wav.readframes(count)
            if len(samples) != count * 2:
                raise ValueError(message)
            return samples, count
    except (wave.Error, EOFError) as exc:
        raise ValueError(message) from exc


class LipSyncEngine:
    engine_name = 'Wav2Lip'

    def __init__(self, batch_size=8):
        if not 1 <= batch_size <= 32:
            raise ValueError('batch_size must be between 1 and 32')
        self.batch_size = batch_size
        self.weights = WEIGHTS
        self.model = None
        self.cache = {}

    def _load(self):
        if self.model is not None:
            return
        if not self.weights.is_file():
            raise RuntimeError(f'Wav2Lip weights missing: {self.weights}')
        digest = hashlib.sha256()
        with self.weights.open('rb') as source:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != SHA256:
            raise RuntimeError('Wav2Lip weights SHA-256 mismatch')
        _validate_livetalking_repo()
        import torch
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        from avatars.wav2lip.models import Wav2Lip
        from avatars.wav2lip import audio
        checkpoint = torch.load(str(self.weights), weights_only=True, map_location='cpu', mmap=True)
        state = checkpoint.get('state_dict', checkpoint)
        state = {key.removeprefix('module.'): value for key, value in state.items()}
        model = Wav2Lip()
        model.load_state_dict(state, strict=True)
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        self.model = model.to(self.device).eval()
        self.torch = torch
        self.audio = audio

    def warmup(self, character, idle_path, meta_path):
        from PIL import Image
        with _LOCK:
            if character not in FACE_BOXES:
                raise ValueError(f'No Wav2Lip face box for {character}')
            idle_path, meta_path = Path(idle_path).resolve(), Path(meta_path).resolve()
            key = (str(idle_path), idle_path.stat().st_mtime_ns, str(meta_path), meta_path.stat().st_mtime_ns)
            if character in self.cache and self.cache[character][3] == key:
                return
            # Validate metadata before loading the model or decoding a potentially large video.
            fps = float(json.loads(meta_path.read_text())['fps'])
            if not math.isfinite(fps) or fps <= 0:
                raise ValueError('idle fps must be finite and positive')
            self._load()
            # Startup warmup visits each character; retain decoded full-size frames
            # for only the character being prepared/rendered now.
            self.cache.clear()
            with tempfile.TemporaryDirectory(prefix='wav2lip-idle-') as tmp:
                subprocess.run(['ffmpeg', '-v', 'error', '-i', str(idle_path), '-q:v', '2', f'{tmp}/%08d.jpg'], check=True)
                frames = []
                for path in sorted(Path(tmp).glob('*.jpg')):
                    with Image.open(path) as image:
                        frames.append(image.convert('RGB'))
            if not frames:
                raise RuntimeError(f'No frames in idle video: {idle_path}')
            width, height = frames[0].size
            box = tuple(round(v * size) for v, size in zip(FACE_BOXES[character], (width, height, width, height)))
            self.cache[character] = (fps, frames, box, key)

    def _mel(self, samples):
        import numpy as np
        from scipy.signal import resample_poly
        audio = np.frombuffer(samples, dtype='<i2').astype(np.float32) / 32768.0
        audio = resample_poly(audio, 2, 3)
        # librosa's centered STFT requires sufficient padding for very short chunks.
        if len(audio) < 800:
            audio = np.pad(audio, (0, 800 - len(audio)))
        mel = self.audio.melspectrogram(audio)
        if not np.isfinite(mel).all():
            raise ValueError('audio produced invalid mel features')
        return mel

    def _predict(self, faces, mels):
        import numpy as np
        # The pinned model was trained on OpenCV BGR images.
        faces = faces[..., ::-1].copy()
        masked = faces.copy()
        masked[:, 128:] = 0
        images = np.concatenate((masked, faces), axis=3).transpose(0, 3, 1, 2).astype(np.float32) / 255
        audio = mels[:, None, :, :].astype(np.float32)
        assert self.model is not None
        with self.torch.no_grad():
            result = self.model(self.torch.from_numpy(audio).to(self.device), self.torch.from_numpy(images).to(self.device))
        return np.clip(result.cpu().numpy().transpose(0, 2, 3, 1)[..., ::-1] * 255, 0, 255).astype(np.uint8)

    def render_chunk(self, character, idle_path, meta_path, audio_bytes, start_frame, output_path):
        import numpy as np
        from PIL import Image, ImageFilter
        if start_frame < 0:
            raise ValueError('start_frame must be nonnegative')
        samples, sample_count = _read_wav(audio_bytes)
        with _LOCK:
            self.warmup(character, idle_path, meta_path)
            fps, frames, box = self.cache[character][:3]
            mel = self._mel(samples)
            if mel.shape[1] < 16:
                mel = np.pad(mel, ((0, 0), (0, 16 - mel.shape[1])), mode='edge')
            count = max(1, math.ceil(sample_count * fps / 24000))
            with tempfile.TemporaryDirectory(prefix='wav2lip-chunk-') as tmp:
                wav_path = Path(tmp) / 'audio.wav'
                wav_path.write_bytes(audio_bytes)
                for offset in range(0, count, self.batch_size):
                    indices = [(start_frame + i) % len(frames) for i in range(offset, min(offset + self.batch_size, count))]
                    faces = np.stack([np.asarray(frames[i].crop(box).resize((256, 256), Image.Resampling.LANCZOS)) for i in indices])
                    chunks = []
                    for i in range(offset, offset + len(indices)):
                        start = min(int(i * 80 / fps), mel.shape[1] - 16)
                        chunks.append(mel[:, start:start + 16])
                    predictions = self._predict(faces, np.stack(chunks))
                    for j, (index, prediction) in enumerate(zip(indices, predictions)):
                        frame = frames[index].copy()
                        width, height = box[2] - box[0], box[3] - box[1]
                        face = Image.fromarray(prediction).resize((width, height), Image.Resampling.LANCZOS)
                        # Keep the original eyes and feather the lower-face transition.
                        mask = Image.new('L', (width, height))
                        from PIL import ImageDraw
                        ImageDraw.Draw(mask).rectangle((0, height // 2, width, height), fill=255)
                        mask = mask.filter(ImageFilter.GaussianBlur(max(1, width // 24)))
                        frame.paste(face, box[:2], mask)
                        # Fast JPEG frame staging avoids the multi-second PNG compression bottleneck.
                        frame.save(Path(tmp) / f'{offset + j:08d}.jpg', quality=95, subsampling=0)
                subprocess.run(['ffmpeg', '-y', '-v', 'error', '-framerate', str(fps), '-i', f'{tmp}/%08d.jpg', '-i', str(wav_path), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', '-movflags', '+faststart', str(output_path)], check=True)
            return (start_frame + count) % len(frames), count
