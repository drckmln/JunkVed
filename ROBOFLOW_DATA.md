# PeraSaBasura v1: data audit for JunkVend

**Attribution:** studies (2025), *PeraSaBasura_plastic-bottle Dataset*, v1,
[Roboflow Universe](https://universe.roboflow.com/studies-sby31/perasabasura_plastic-bottle/dataset/1),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Accessed December 8,
2026. The local import copies and renames images into folders, adds source and
audit metadata, and leaves the downloaded image bytes and source labels intact.

## What was obtained

- Roboflow reports **350** classification images (250 train, 100 validation,
  **0 test**). The published version is auto-oriented and stretched to 640×640;
  no augmentations are listed. Its labels describe nominal size alone. The
  page does not supply resin verification, shape labels, or physical bottle IDs.
- The Folder-format export endpoint required authorization (HTTP 401 without a
  key). The **12 public v1 preview thumbnails** were downloaded to
  `public_datasets/perasabasura-v1-preview/`: 4 at 250 mL, 2 at 350 mL, 1 at
  500 mL, 5 at 1 L, none at 1.5 L. Each is 200×200. No exact byte duplicates
  were found in that preview; the images have no known physical group or split
  assignments, so this is **not** an independence check on the 350-image export.
- JunkVend's existing detector and full-bottle crop check kept 3 of the 12
  thumbnails, found no bottle in 8, and flagged 1 cut-off bottle. This checks
  preview compatibility, not classifier accuracy or performance of the full
  640×640 export.

To import all 350 images, sign in to Roboflow, open the v1 **Download Dataset**
page, select **Folder** (single-label classification), and download the ZIP.
Provide the ZIP or its local path; no credential is needed for the importer:

```powershell
python rpi/import_roboflow.py --archive C:\path\to\perasabasura-v1.zip
```

The importer retains source split, label, nominal volume, and hashes. The public
directory is separate from `pet_dataset/`. If the complete export is used for
size-only pretraining, keep it separate from the PET acceptance dataset and do
not use its source validation set as proof of generalization to new physical
bottles. The exact label match with the old size-preview `best.onnx` is not
evidence of independent evaluation, since its training image list is unknown.

## Label mapping and remaining physical coverage

The mapping below records **the volume asserted by the source label**. No public
thumbnail was promoted to an acceptance profile. A `pet_<volume>ml_<shape>`
assignment requires verified PET resin, marked volume, and a shape approved by
the team, with a distinct physical-item record for split assignment.

| Roboflow label | Nominal size only | Verified local coverage | Physical examples still required |
| --- | ---: | --- | --- |
| `pb_250ml` | 250 mL | One round bottle in train (3 photos) | Independent validation and test bottles; more train bottles |
| `pb_350ml` | 350 mL | None | Train, validation, and test bottles |
| `pb_500ml` | 500 mL | One round bottle in train (2 photos) | Independent validation and test bottles; more train bottles |
| `pb_1L` | 1,000 mL | None | Train, validation, and test bottles |
| `pb_1.5L` | 1,500 mL | None | Train, validation, and test bottles |
| None | Look-alike non-PET | None | Verified glass, metal, or non-PET plastic bottles resembling accepted profiles |
| None | Unsupported PET | None | Verified PET with out-of-range sizes or disallowed shapes |

All five existing local photos passed the detector crop check and have capture
notes from the team. The current folders have **no validation or test images**.
For one shape per supported size and both reject labels, at least **19 more
distinct items** are needed just to put one item per class into every split
(21 total required for structural coverage, 2 already present). That is a
pipeline minimum, not enough evidence of real-world reliability. Use multiple
bottles per class and hold out brands or variants when evaluating generalization.
Rehearse empty views, multiple/clipped bottles, and valid-looking bottles that
are outside the permitted weight range as separate kiosk rejection tests.

## Leakage and model status

`train_pet.py` now requires each photo to have a physical-item ID and evidence
from the capture tool or a manually supplied `verified_samples.csv`. It checks
that IDs, exact decoded duplicates, and likely near-duplicates do not cross
splits. It also rejects copied imports that match known public file or pixel
hashes. Fingerprints do not prove two different views came from different
bottles; preserve physical IDs across all captures and avoid reusing held-out
items in training or initial weights.

Acceptance training is blocked until the verified data covers every supported
volume and both rejection labels in train, validation, and test. No acceptance
accuracy, false-accept rate, or deployment model can be derived from the data
currently available. After data collection, use `train_pet.py --audit-only`
first, then train and evaluate on the physical test set. Validate the exported
ONNX and the entire deposit flow on the Pi; in particular, verify both camera
rejection and the existing load-cell and routing checks.
