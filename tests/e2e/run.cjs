// Levanta un servidor por grupo, recorre la interfaz y los cierra. Uso: make e2e
const { spawn } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");
const root = path.resolve(__dirname, "../..");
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
    const limit = setTimeout(() => finish(Error(group + ": superó 90 segundos")), 90000);
    server.on("exit", () => finish(Error(group + ": el servidor terminó antes de tiempo")));
    readline.createInterface({ input: server.stdout }).once("line", (url) => suite(url.trim(), group).then(() => finish(), finish));
  });
}
Promise.allSettled((suite.groups || ["todo"]).map(run)).then((results) => {
  const failed = results.filter((r) => r.status === "rejected");
  failed.forEach((r) => console.error(r.reason));
  console.log(failed.length ? "Navegador con fallos" : "Navegador correcto");
  process.exit(failed.length ? 1 : 0);
});
