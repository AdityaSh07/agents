const MAX_SIDE = 1800; // enough to read a receipt
const QUALITY = 0.85;

/** Make a photo small enough to upload. Phone photos are often over the 2 MB limit. */
export async function shrink(file: File): Promise<Blob> {
  const image = await createImageBitmap(file).catch(() => {
    throw new Error("This file can't be opened as an image. Use a JPG or PNG.");
  });
  const scale = Math.min(1, MAX_SIDE / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#fff"; // JPEG has no transparency
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("This image couldn't be read."))),
      "image/jpeg",
      QUALITY,
    ),
  );
}
