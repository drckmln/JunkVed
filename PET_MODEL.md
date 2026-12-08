# Train and validate JunkVend’s PET profile model

`best.onnx` is the original **size preview** model. The Raspberry Pi controller
requires `rpi/ai/models/pet_acceptance.onnx` (or a path in `JUNKVEND_PET_MODEL`)
before it can take real deposits. The camera workflow finds one complete bottle,
classifies the cropped bottle using the new model, and requires the same class in
three consecutive frames at **85% confidence or higher**. An ineligible or
unstable match goes to the reject flow. A visual match still goes through the
existing weight and routing checks before credit is applied.

The model estimates **visual eligibility** for profiles learned from labeled
bottles. A normal RGB camera cannot chemically identify PET or measure volume;
the size shown is the nominal volume associated with the predicted profile.

## 1. Collect and label photos

Verify the resin marking and printed volume on each training bottle. Capture
photos with the full bottle in frame, from the Pi camera or with the same
chamber, background, and lighting. Include different bottle brands, labels,
colors, and orientations expected on the machine. Group all photos of the same
physical item in **one** split so the test set contains genuinely unseen items.

Use the capture tool to name and verify one physical item at a time:

```powershell
python rpi\capture_pet.py --label pet_500ml_round --item water-01
```

Enter a verification note (for example, `PET 1 on base; 500 mL on label`). In
the preview, press **C** to save each view and **Q** to finish that item. The
tool uses the same detector as training, so it skips incomplete, empty, or
multiple-bottle frames. It saves to `pet_dataset/` and assigns each physical
bottle to one split; reuse the same item ID if you photograph it again. The
first three distinct items of each class fill `train`, `val`, and `test`.
Collect additional distinct bottles per class, including look-alike rejects;
lots of views of one bottle do not replace independent examples.

Use this layout. `train`, `val`, and `test` must each have the same class folders
and usable images in each folder:

```text
pet_dataset/
  train/
    pet_250ml_round/
    pet_350ml_round/
    pet_500ml_round/
    pet_1000ml_contoured/
    pet_1500ml_contoured/
    non_pet/
    unsupported_pet/
  val/     # Repeat the same class folders using different bottles
  test/    # Repeat the same class folders using held-out bottles
```

| Class | How to label it | Kiosk outcome |
| --- | --- | --- |
| `pet_<volume>ml_<shape>` | Verified PET of an approved profile. Volumes: `250`, `350`, `500`, `1000`, `1500`. Shapes: `round`, `square`, `contoured`. | 250/350 → PET Small; 500 → PET Medium; 1000/1500 → PET Large. |
| `non_pet` | Bottle-like negatives such as glass, metal, or verified non-PET plastic, including ones that resemble approved bottles. | Reject |
| `unsupported_pet` | Verified PET that the team does not accept, such as an out-of-range size or disallowed shape. | Reject |

The positives above are examples. Add shape/size combinations that the team
actually accepts and provide photos for each such class. Do not use the
five-size `test_images` folder for training; it has no verified resin and shape
labels or suitable reject examples.

See [the Roboflow data audit](ROBOFLOW_DATA.md) for import and attribution.
Public size-only photos are stored separately and do not count as verified
acceptance samples. For physical photos captured outside the tool, record each
relative path, physical bottle ID, class, split, and actual verification note in
`pet_dataset/verified_samples.csv` using the header
`file,item_id,label,split,evidence`. Reuse the same ID for all photos of one
physical bottle. The trainer requires these records or the capture tool's
`_items` metadata, and rejects split overlap and suspicious duplicate images.

## 2. Train and export

On the training computer (dependencies are in `rpi/requirements.txt`), pass
the path to the collected dataset:

```powershell
python rpi\train_pet.py --data pet_dataset --audit-only
python rpi\train_pet.py --data pet_dataset
```

Training downloads pretrained YOLO classification weights on the first run,
crops each photo with the same bottle detector and rules as the kiosk, and
reports the number of usable crops in each split/class. A photo that has no
bottle box, multiple boxes, or a box clipped at the frame edge is skipped.
Retake unusable examples; include **bottle-like** negatives that the detector
does box. Training reports held-out top-1 accuracy, thresholded wrong-profile
and false-accept counts, and exports a separate ONNX model. Use `--device 0`
on a CUDA training machine or the default CPU. Provide
`--output` for a new path if retraining. Copy the exported model to the Pi;
training outputs and the local weights are not tracked by default.
`--initial-weights` optionally accepts a trusted PyTorch classification `.pt`
checkpoint from separate size-only pretraining. Track its sources, and keep all
held-out physical bottles out of both pretraining and acceptance training.

## 3. Test on the laptop and the Pi

```powershell
python rpi\test_ai.py --webcam --pet-model rpi\ai\models\pet_acceptance.onnx
python rpi\test_ai.py --image C:\path\to\held_out_photos --pet-model rpi\ai\models\pet_acceptance.onnx
```

On the Pi, use the hardware configuration in [HARDWARE_DEMO.md](HARDWARE_DEMO.md).
The camera test honors `JUNKVEND_CAMERA_SOURCE`, including `picamera2` for CSI.
The live view shows the matched shape, nominal size, category, and confidence
for eligible profiles. Single photos are diagnostic; they cannot satisfy the
three-frame rule. The webcam command works as a size preview when no PET model
is installed.

Rehearse using unseen accepted bottles, look-alike non-PET bottles, unsupported
PET, an empty frame, and two bottles in view. Check for **false accepts** and
wrong payout categories, not only overall accuracy. Use the actual chamber
lighting and repeat at the placement positions used by the chute. Only deploy
the trained model after the team verifies acceptable results on the prototype.
