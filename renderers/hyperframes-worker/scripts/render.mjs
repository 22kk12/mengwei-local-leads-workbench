import fs from "node:fs/promises";
import path from "node:path";

function getArg(name) {
  const index = process.argv.indexOf(name);
  return index >= 0 ? process.argv[index + 1] : undefined;
}

async function main() {
  const payloadPath = getArg("--payload");
  if (!payloadPath) {
    throw new Error("Missing --payload <json-path>");
  }

  const payload = JSON.parse(await fs.readFile(payloadPath, "utf8"));
  const inputPath = path.resolve(payload.input_path);
  const outputPath = path.resolve(payload.output_path);

  await fs.mkdir(path.dirname(outputPath), { recursive: true });

  // 第一版先把本地 worker 链路接通。
  // 真正的 HyperFrames composition 渲染将在这个壳上继续演进。
  await fs.copyFile(inputPath, outputPath);

  process.stdout.write(
    JSON.stringify({
      output_path: outputPath,
      renderer_used: "hyperframes-shell",
    }),
  );
}

main().catch((error) => {
  process.stderr.write(String(error?.message || error));
  process.exit(1);
});
