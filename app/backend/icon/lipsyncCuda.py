"""Local MuseTalk v1.5 adapter. Models and source remain in .runtime."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import wave

_ROOT = Path(__file__).resolve().parents[2] / 'icon'
_SOURCE = _ROOT / '.runtime' / 'MuseTalk'
_MODEL = _ROOT / '.runtime' / 'models' / 'musetalk'
_LOCK = threading.RLock()
_REQUIRED = ('musetalkV15/musetalk.json', 'musetalkV15/unet.pth',
             'sd-vae/config.json', 'sd-vae/diffusion_pytorch_model.bin',
             'whisper/config.json', 'whisper/pytorch_model.bin', 'whisper/preprocessor_config.json',
             'dwpose/dw-ll_ucoco_384.pth', 'face-detection/s3fd-619a316812.pth', 'face-parse-bisent/79999_iter.pth',
             'face-parse-bisent/resnet18-5c106cde.pth')


class MuseTalkLipSync:
    def __init__(self, batch_size=8):
        if batch_size < 1:
            raise ValueError('batch_size must be positive')
        self.batch_size = batch_size
        self.model_dir = Path(os.environ.get('AVATAR_MUSETALK_MODEL_DIR', _MODEL)).expanduser().resolve()
        self.cache = {}
        self.loaded = False

    def _load(self):
        if self.loaded:
            return
        if not (_SOURCE / 'musetalk').is_dir():
            raise RuntimeError(f'MuseTalk source missing at {_SOURCE}; run script/setupMusetalk.sh')
        missing = [name for name in _REQUIRED if not (self.model_dir / name).is_file() or not (self.model_dir / name).stat().st_size]
        if missing:
            raise RuntimeError(f'MuseTalk weights missing in {self.model_dir}: {", ".join(missing)}; run script/downloadMusetalkWeights.sh')
        try:
            import torch
            if not torch.cuda.is_available():
                raise RuntimeError('MuseTalk requires CUDA; no CUDA device is available')
            import cv2
            import numpy as np
            from transformers import WhisperModel
            sys.path.insert(0, str(_SOURCE))
            sys.path.insert(0, str(_SOURCE / 'musetalk' / 'utils'))
            import face_detection.detection.sfd.sfd_detector as sfd_detector
            sfd_detector.load_url = lambda url: torch.load(str(self.model_dir / 'face-detection/s3fd-619a316812.pth'), map_location='cpu', weights_only=True)
            # Upstream preprocessing and face parser use paths relative to cwd.
            # A private temporary directory supplies those paths without modifying checkout.
            with tempfile.TemporaryDirectory(prefix='musetalk-paths-') as tmp:
                Path(tmp, 'models').symlink_to(self.model_dir, target_is_directory=True)
                Path(tmp, 'musetalk').symlink_to(_SOURCE / 'musetalk', target_is_directory=True)
                old_cwd = os.getcwd()
                try:
                    os.chdir(tmp)
                    from musetalk.utils.preprocessing import get_landmark_and_bbox, coord_placeholder
                    from musetalk.utils.face_parsing import FaceParsing
                    from musetalk.utils.blending import get_image
                    from musetalk.utils.audio_processor import AudioProcessor
                    from musetalk.models.vae import VAE
                    from musetalk.models.unet import UNet, PositionalEncoding
                    device = torch.device('cuda:0')
                    vae = VAE(model_path=str(self.model_dir / 'sd-vae'))
                    unet = UNet(unet_config=str(self.model_dir / 'musetalkV15/musetalk.json'), model_path=str(self.model_dir / 'musetalkV15/unet.pth'), device=device)
                    pe = PositionalEncoding(d_model=384).half().to(device)
                    vae.vae = vae.vae.half().to(device)
                    unet.model = unet.model.half().to(device)
                    whisper = WhisperModel.from_pretrained(str(self.model_dir / 'whisper')).to(device=device, dtype=unet.model.dtype).eval()
                    whisper.requires_grad_(False)
                    parser = FaceParsing(left_cheek_width=90, right_cheek_width=90)
                    audio = AudioProcessor(feature_extractor_path=str(self.model_dir / 'whisper'))
                finally:
                    os.chdir(old_cwd)
        except ImportError as exc:
            raise RuntimeError(f'MuseTalk dependency missing: {exc}. Install the MuseTalk requirements in its environment.') from exc
        self.torch, self.cv2, self.np = torch, cv2, np
        self.landmarks, self.placeholder, self.blend = get_landmark_and_bbox, coord_placeholder, get_image
        self.vae, self.unet, self.pe, self.whisper, self.parser, self.audio = vae, unet, pe, whisper, parser, audio
        self.device = device
        self.loaded = True

    def warmup(self, character, idle_path, meta_path):
        with _LOCK:
            self._load()
            idle_path, meta_path = Path(idle_path).resolve(), Path(meta_path).resolve()
            key = (character, str(idle_path), idle_path.stat().st_mtime_ns, str(meta_path), meta_path.stat().st_mtime_ns)
            if key in self.cache:
                return
            fps = int(json.loads(meta_path.read_text())['fps'])
            if fps <= 0:
                raise ValueError('idle fps must be positive')
            with tempfile.TemporaryDirectory(prefix='musetalk-frames-') as tmp:
                subprocess.run(['ffmpeg', '-v', 'error', '-i', str(idle_path), f'{tmp}/%08d.png'], check=True)
                files = sorted(str(p) for p in Path(tmp).glob('*.png'))
                if not files:
                    raise RuntimeError(f'No frames in idle video: {idle_path}')
                with self.torch.no_grad():
                    boxes, frames = self.landmarks(files, 0)
                    if len(boxes) != len(frames) or any(tuple(b) == self.placeholder for b in boxes):
                        raise RuntimeError(f'Face detection failed for an idle frame: {character}')
                    latents, adjusted = [], []
                    for box, frame in zip(boxes, frames):
                        x1, y1, x2, y2 = map(int, box)
                        y2 = min(y2 + 10, frame.shape[0])
                        if x2 <= x1 or y2 <= y1:
                            raise RuntimeError(f'Invalid face bounds for {character}: {box}')
                        crop = self.cv2.resize(frame[y1:y2, x1:x2], (256, 256), interpolation=self.cv2.INTER_LANCZOS4)
                        latents.append(self.vae.get_latents_for_unet(crop))
                        adjusted.append((x1, y1, x2, y2))
            self.cache = {k: v for k, v in self.cache.items() if k[0] != character}
            self.cache[key] = (fps, frames, adjusted, latents)

    def render_chunk(self, character, idle_path, meta_path, audio_bytes, start_frame, output_path):
        if start_frame < 0:
            raise ValueError('start_frame must be nonnegative')
        try:
            with wave.open(io.BytesIO(audio_bytes), 'rb') as wav:
                if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getcomptype()) != (1, 2, 24000, 'NONE') or not wav.getnframes():
                    raise ValueError('audio must be nonempty 24 kHz mono 16-bit PCM WAV')
        except (wave.Error, EOFError) as exc:
            raise ValueError('audio must be nonempty 24 kHz mono 16-bit PCM WAV') from exc
        with _LOCK:
            self.warmup(character, idle_path, meta_path)
            fps, frames, boxes, latents = next(v for k, v in self.cache.items() if k[0] == character)
            with tempfile.TemporaryDirectory(prefix='musetalk-chunk-') as tmp, self.torch.no_grad():
                wav_path = Path(tmp, 'audio.wav')
                wav_path.write_bytes(audio_bytes)
                features, length = self.audio.get_audio_feature(str(wav_path))
                chunks = self.audio.get_whisper_chunk(features, self.device, self.unet.model.dtype, self.whisper, length, fps=fps, audio_padding_length_left=2, audio_padding_length_right=2)
                if not chunks:
                    raise ValueError('audio is too short to produce a video frame')
                for offset in range(0, len(chunks), self.batch_size):
                    batch = chunks[offset:offset + self.batch_size]
                    indices = [(start_frame + offset + i) % len(frames) for i in range(len(batch))]
                    audio_batch = self.torch.stack(batch).to(self.device)
                    latent_batch = self.torch.cat([latents[i] for i in indices], dim=0).to(device=self.device, dtype=self.unet.model.dtype)
                    predicted = self.unet.model(latent_batch, self.torch.tensor([0], device=self.device), encoder_hidden_states=self.pe(audio_batch)).sample
                    for i, (index, result) in enumerate(zip(indices, self.vae.decode_latents(predicted))):
                        x1, y1, x2, y2 = boxes[index]
                        face = self.cv2.resize(result.astype(self.np.uint8), (x2-x1, y2-y1))
                        combined = self.blend(frames[index].copy(), face, boxes[index], mode='jaw', fp=self.parser)
                        if not self.cv2.imwrite(f'{tmp}/{offset+i:08d}.png', combined):
                            raise RuntimeError('Could not write rendered frame')
                subprocess.run(['ffmpeg', '-y', '-v', 'error', '-framerate', str(fps), '-i', f'{tmp}/%08d.png', '-i', str(wav_path), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(output_path)], check=True)
                return (start_frame + len(chunks)) % len(frames), len(chunks)
