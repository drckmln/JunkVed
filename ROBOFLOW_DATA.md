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
- The supplied Folder-format ZIP passed its integrity check and matches the
  published v1 counts. All **350** images decoded at 640×640. Each size has
  **50 train and 20 validation images**. The archive's README lists CC BY 4.0,
  the same source as above, and no extra verification of resin or shape.
- The full export was imported to `public_datasets/perasabasura-v1/` with
  `roboflow_manifest.json`. The earlier 12 public thumbnails remain in
  `public_datasets/perasabasura-v1-preview/` as a separate preview.

To reproduce the import in a fresh checkout using the supplied ZIP:

```powershell
python rpi/import_roboflow.py --archive PeraSaBasura_plastic-bottle.v1i.folder.zip
```

The importer retains source split, label, nominal volume, and hashes. The public
directory is separate from `pet_dataset/`. If the complete export is used for
size-only pretraining, keep it separate from the PET acceptance dataset and do
not use its source validation set as proof of generalization to new physical
bottles. The exact label match with the old size-preview `best.onnx` is not
evidence of independent evaluation, since its training image list is unknown.

## Full-export compatibility and split audit

Running the current kiosk detector and crop check over the original split
folders kept **111 of 350 images (31.7%)**. In the rest, the detector found no
bottle in 209, flagged 19 boxes touching the frame edge, and found multiple
boxes in 11.

| Roboflow label | Usable single-bottle crops |
| --- | ---: |
| `pb_250ml` | 50/70 |
| `pb_350ml` | 7/70 |
| `pb_500ml` | 13/70 |
| `pb_1L` | 15/70 |
| `pb_1.5L` | 26/70 |

There were no identical files or decoded image pairs across train and validation.
A DCT perceptual hash comparison (Hamming distance ≤3) flagged **94
cross-split pairs** involving 43 train and 35 validation images. Three
same-label original filename groups also crossed splits. The flags warrant
review; a similar hash or filename does not establish the physical identity of
a bottle. Use a separately held-out physical test set for any accuracy claim.

## Label mapping and remaining physical coverage

The mapping below records **the volume asserted by the source label**. No public
image was promoted to an acceptance profile. A `pet_<volume>ml_<shape>`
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
