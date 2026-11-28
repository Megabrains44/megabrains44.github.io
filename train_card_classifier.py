"""
Train an image classifier (EfficientNet-B0 backbone) on the
Playing Cards dataset (53 classes).

Expected dataset layout (torchvision ImageFolder format):

    <DATA_DIR>/
        train/<class_name>/*.jpg
        valid/<class_name>/*.jpg
        test/<class_name>/*.jpg

This matches the Kaggle "Cards Image Dataset - Classification" structure.

Run:  python train_card_classifier.py
Deps: torch torchvision timm tqdm matplotlib
"""

import os
import torch
import torch.nn as nn
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
import timm
from tqdm import tqdm

# ---------------------------------------------------------------------------
# Config  (edit these)
# ---------------------------------------------------------------------------
DATA_DIR    = "data"      # folder containing train/ valid/ test/
NUM_CLASSES = 53
IMG_SIZE    = 128
BATCH_SIZE  = 32
EPOCHS      = 15
LR          = 1e-3
NUM_WORKERS = 4
CKPT_PATH   = "best_card_classifier.pth"

DEVICE = (
    "cuda" if torch.cuda.is_available()
    else "mps" if torch.backends.mps.is_available()
    else "cpu"
)

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
class SimpleCardClassifier(nn.Module):
    def __init__(self, num_classes=53, pretrained=True):
        super().__init__()
        # EfficientNet-B0 backbone; input (3, 128, 128)
        self.base_model = timm.create_model("efficientnet_b0", pretrained=pretrained)
        # Keep everything except the original classification head
        self.features = nn.Sequential(*list(self.base_model.children())[:-1])

        enet_out_size = 1280
        self.classifier = nn.Sequential(
            nn.Flatten(),            # guards the (B,1280,1,1) -> (B,1280) shape
            nn.Dropout(0.2),
            nn.Linear(enet_out_size, num_classes),
        )

    def forward(self, x):
        x = self.features(x)
        return self.classifier(x)

# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------
IMAGENET_MEAN = [0.485, 0.456, 0.406]
IMAGENET_STD  = [0.229, 0.224, 0.225]

train_tfms = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.RandomHorizontalFlip(),
    transforms.RandomRotation(10),
    transforms.ToTensor(),
    transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
])

eval_tfms = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
])


def make_loaders(data_dir):
    train_ds = datasets.ImageFolder(os.path.join(data_dir, "train"), train_tfms)
    valid_ds = datasets.ImageFolder(os.path.join(data_dir, "valid"), eval_tfms)
    test_ds  = datasets.ImageFolder(os.path.join(data_dir, "test"),  eval_tfms)

    train_loader = DataLoader(train_ds, batch_size=BATCH_SIZE, shuffle=True,
                              num_workers=NUM_WORKERS, pin_memory=True)
    valid_loader = DataLoader(valid_ds, batch_size=BATCH_SIZE, shuffle=False,
                              num_workers=NUM_WORKERS, pin_memory=True)
    test_loader  = DataLoader(test_ds,  batch_size=BATCH_SIZE, shuffle=False,
                              num_workers=NUM_WORKERS, pin_memory=True)
    return train_loader, valid_loader, test_loader, train_ds.classes

# ---------------------------------------------------------------------------
# Train / eval loop
# ---------------------------------------------------------------------------
def run_epoch(model, loader, criterion, optimizer=None):
    is_train = optimizer is not None
    model.train() if is_train else model.eval()

    running_loss, correct, total = 0.0, 0, 0
    with torch.set_grad_enabled(is_train):
        for images, labels in tqdm(loader, leave=False):
            images, labels = images.to(DEVICE), labels.to(DEVICE)

            if is_train:
                optimizer.zero_grad()
            outputs = model(images)
            loss = criterion(outputs, labels)
            if is_train:
                loss.backward()
                optimizer.step()

            running_loss += loss.item() * images.size(0)
            correct += (outputs.argmax(1) == labels).sum().item()
            total += labels.size(0)

    return running_loss / total, correct / total


def plot_history(history, path="training_curves.png"):
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return
    epochs = range(1, len(history["train_loss"]) + 1)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4))
    ax1.plot(epochs, history["train_loss"], label="train")
    ax1.plot(epochs, history["val_loss"],   label="val")
    ax1.set_title("Loss"); ax1.set_xlabel("epoch"); ax1.legend()
    ax2.plot(epochs, history["train_acc"], label="train")
    ax2.plot(epochs, history["val_acc"],   label="val")
    ax2.set_title("Accuracy"); ax2.set_xlabel("epoch"); ax2.legend()
    fig.tight_layout(); fig.savefig(path, dpi=120)
    print(f"Saved training curves to {path}")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    print(f"Using device: {DEVICE}")
    train_loader, valid_loader, test_loader, classes = make_loaders(DATA_DIR)

    model = SimpleCardClassifier(num_classes=NUM_CLASSES).to(DEVICE)
    criterion = nn.CrossEntropyLoss()
    optimizer = torch.optim.Adam(model.parameters(), lr=LR)

    history = {"train_loss": [], "val_loss": [], "train_acc": [], "val_acc": []}
    best_acc = 0.0

    for epoch in range(1, EPOCHS + 1):
        tr_loss, tr_acc = run_epoch(model, train_loader, criterion, optimizer)
        va_loss, va_acc = run_epoch(model, valid_loader, criterion)

        history["train_loss"].append(tr_loss); history["val_loss"].append(va_loss)
        history["train_acc"].append(tr_acc);   history["val_acc"].append(va_acc)

        print(f"Epoch {epoch:02d}/{EPOCHS} | "
              f"train loss {tr_loss:.4f} acc {tr_acc:.3f} | "
              f"val loss {va_loss:.4f} acc {va_acc:.3f}")

        if va_acc > best_acc:
            best_acc = va_acc
            torch.save({"model_state": model.state_dict(), "classes": classes}, CKPT_PATH)
            print(f"  -> saved new best ({best_acc:.3f}) to {CKPT_PATH}")

    plot_history(history)

    # Final test evaluation using the best checkpoint
    ckpt = torch.load(CKPT_PATH, map_location=DEVICE)
    model.load_state_dict(ckpt["model_state"])
    te_loss, te_acc = run_epoch(model, test_loader, criterion)
    print(f"\nBest val acc: {best_acc:.3f} | Test acc: {te_acc:.3f}")


@torch.no_grad()
def predict(image_path, ckpt_path=CKPT_PATH):
    """Classify a single image with a trained checkpoint."""
    from PIL import Image
    ckpt = torch.load(ckpt_path, map_location=DEVICE)
    classes = ckpt["classes"]
    model = SimpleCardClassifier(num_classes=len(classes), pretrained=False).to(DEVICE)
    model.load_state_dict(ckpt["model_state"]); model.eval()

    img = Image.open(image_path).convert("RGB")
    x = eval_tfms(img).unsqueeze(0).to(DEVICE)
    probs = model(x).softmax(1)[0]
    idx = probs.argmax().item()
    return classes[idx], probs[idx].item()


if __name__ == "__main__":
    main()
