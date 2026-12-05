"""Frozen pretrained backbone + preprocessing.

The backbone is never fine-tuned (CPU-only budget); a light head is trained on
its L2-normalised embeddings. Frozen self-supervised features (DINOv2) also keep
the feature space generic, which is what makes distance-based detection of
unfamiliar images work.
"""
from __future__ import annotations

import timm
import torch
from PIL import Image
from torchvision import transforms as T

from . import config as C

MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)

eval_tf = T.Compose([
    T.Resize(C.IMG_SIZE, interpolation=T.InterpolationMode.BICUBIC),
    T.CenterCrop(C.IMG_SIZE),
    T.ToTensor(),
    T.Normalize(MEAN, STD),
])

# Field-style augmentation used to make extra training views: framing, lighting,
# colour cast, blur and orientation all differ between a lab bench and a farm.
aug_tf = T.Compose([
    T.RandomResizedCrop(C.IMG_SIZE, scale=(0.35, 1.0), interpolation=T.InterpolationMode.BICUBIC),
    T.RandomHorizontalFlip(),
    T.RandomVerticalFlip(),
    T.RandomRotation(25),
    T.ColorJitter(0.4, 0.4, 0.35, 0.04),
    T.RandomApply([T.GaussianBlur(5, sigma=(0.1, 2.0))], p=0.3),
    T.RandomGrayscale(p=0.05),
    T.ToTensor(),
    T.Normalize(MEAN, STD),
])


def load_backbone(key: str = C.DEFAULT_BACKBONE) -> torch.nn.Module:
    name = C.BACKBONES[key]
    kw = {"img_size": C.IMG_SIZE} if "vit" in name else {}
    m = timm.create_model(name, pretrained=True, num_classes=0, **kw)
    return m.eval()


@torch.inference_mode()
def embed(model: torch.nn.Module, batch: torch.Tensor) -> torch.Tensor:
    f = model(batch)
    return torch.nn.functional.normalize(f, dim=1)


def embed_pil(model: torch.nn.Module, images: list[Image.Image]) -> torch.Tensor:
    x = torch.stack([eval_tf(im.convert("RGB")) for im in images])
    return embed(model, x)
