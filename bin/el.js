#!/usr/bin/env node
/**
 * evidence-ledger CLI 包装器：把 npx/全局 bin 调用转发给 Python 入口 scripts/el.py。
 * 要求：Node.js >= 18，Python >= 3.10（仅标准库）。
 * 不做任何参数改写，退出码原样透传。
 */
const { spawn } = require("child_process");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const SCRIPT = path.join(ROOT, "scripts", "el.py");
const CANDIDATES = process.platform === "win32"
  ? ["python", "py", "python3"]
  : ["python3", "python"];

function run(index) {
  if (index >= CANDIDATES.length) {
    console.error(
      "evidence-ledger: Python 3.10+ not found on PATH. " +
        "Install Python and retry, or run `python scripts/el.py <command>` manually."
    );
    process.exit(2);
  }
  let settled = false;
  const child = spawn(
    CANDIDATES[index],
    ["-X", "utf8", SCRIPT, ...process.argv.slice(2)],
    { stdio: "inherit" }
  );
  child.on("error", () => {
    if (!settled) {
      settled = true;
      run(index + 1);
    }
  });
  child.on("exit", (code, signal) => {
    if (settled) return;
    settled = true;
    if (signal) {
      process.kill(process.pid, signal);
      return;
    }
    process.exit(code === null ? 1 : code);
  });
}

run(0);