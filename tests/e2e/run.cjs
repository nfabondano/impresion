// Levanta un servidor por grupo, recorre la interfaz y los cierra. Uso: make e2e
const { spawn } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");
const root = path.resolve(__dirname, "../..");
// Un equipo de GitHub tiene pocos núcleos: menos grupos a la vez y más margen.
const [SLOTS, SECONDS] = process.env.CI ? [2, 300] : [6, 90];
const suite = require(path.resolve(process.argv[2] || path.join(__dirname, "studio.cjs")));

function run(group) {
  return new Promise((resolve, reject) => {
    const server = spawn(path.join(root, ".venv/bin/python"), [path.join(__dirname, "serve.py")], {
      cwd: root,
      env: { ...process.env, ...(group === "conexion" && { CONEXION: "1" }) },
      stdio: ["ignore", "pipe", "inherit"],
    });
    const finish = (error) => {
      clearTimeout(limit);
      server.kill();
      error ? reject(error) : resolve();
    };
    const limit = setTimeout(() => finish(Error(group + `: superó ${SECONDS} segundos`)), SECONDS * 1000);
    server.on("exit", () => finish(Error(group + ": el servidor terminó antes de tiempo")));
    readline.createInterface({ input: server.stdout }).once("line", (url) => suite(url.trim(), group).then(() => finish(), finish));
  });
}
const waiting = [...(suite.groups || ["todo"])];
const results = [];
async function worker() {
  while (waiting.length) results.push(...(await Promise.allSettled([run(waiting.shift())])));
}
Promise.all(Array.from({ length: SLOTS }, worker)).then(() => {
  const failed = results.filter((r) => r.status === "rejected");
  failed.forEach((r) => console.error(r.reason));
  console.log(failed.length ? "Navegador con fallos" : "Navegador correcto");
  process.exit(failed.length ? 1 : 0);
});
