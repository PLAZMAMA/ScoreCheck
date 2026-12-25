#!/bin/sh
# homr's models. GitHub blocks web pages from fetching them, so they are served next to the app.
set -eu
mkdir -p "$(dirname "$0")/models"
cd "$(dirname "$0")/models"
for m in \
  segnet_308-3296ccd40960f90ca6ab9c035cca945675d30a0f_fp16 \
  encoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497 \
  decoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497 \
  staff_pieces_h1-165e413e0edb2d8d2486e2bface8f345e6641ec9 \
  staff_relations_pdmx2-cc40992a36690003f7ed2bebe197016f19242fa6 \
  numbers_v1
do
  if [ -f "$m.onnx" ]; then continue; fi
  echo "$m"
  curl -fL --progress-bar --retry 3 -o "$m.zip" \
    "https://github.com/liebharc/homr/releases/download/onnx_checkpoints/$m.zip"
  unzip -q -o "$m.zip" "$m.onnx"
  rm "$m.zip"
done
echo "Models ready in $PWD"
