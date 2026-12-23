// Starts what the test needs on free local ports, and stops exactly that:
// a stand-in for Gmail, the tracker Worker (wrangler dev, local D1) and the app,
// from source or, with E2E_APP_IMAGE set, from the built image.
import { execFile, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const run = promisify(execFile);
const e2e = path.dirname(fileURLToPath(import.meta.url));
const root = path.dirname(e2e);
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

/** The URL to use, or an error: the test writes to it, so only this machine's. */
function localDatabase(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error("Set DATABASE_URL to a local PostgreSQL database");
  }
  if (
    !/^postgres(ql)?(\+\w+)?:$/.test(url.protocol) ||
    !LOCAL_HOSTS.has(url.hostname) ||
    url.searchParams.has("host")
  ) {
    throw new Error("Refusing to run: DATABASE_URL must point to localhost");
  }
  return value;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer().once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

/** Google's token and send endpoints, keeping what was sent in memory. */
async function fakeGmail() {
  const messages = [];
  const accessToken = randomBytes(18).toString("base64url");
  const server = http.createServer((request, response) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => {
      const reply = (status, body) => {
        response.writeHead(status, { "Content-Type": "application/json" });
        response.end(JSON.stringify(body));
      };
      if (request.url === "/token") {
        return reply(200, { access_token: accessToken, expires_in: 3600 });
      }
      if (request.url === "/send" && request.headers.authorization === `Bearer ${accessToken}`) {
        const { raw } = JSON.parse(Buffer.concat(chunks).toString());
        messages.push(Buffer.from(raw, "base64url").toString());
        return reply(200, { id: String(messages.length) });
      }
      return reply(404, {});
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    messages,
    close: () => {
      server.closeAllConnections();
      server.close();
    },
  };
}

/** A process in its own group, so that stopping it also stops its children. */
function start(name, command, args, { log, ...options }) {
  const child = spawn(command, args, { ...options, detached: true, stdio: ["ignore", log, log] });
  const exited = new Promise((resolve) => {
    child.once("exit", resolve);
    child.once("error", resolve);
  });
  const running = () => child.exitCode === null && child.signalCode === null;
  return {
    name,
    running,
    async stop() {
      if (!child.pid) return;
      const signal = (kind) => {
        try {
          process.kill(-child.pid, kind);
        } catch {
          // The whole group has gone.
        }
      };
      signal("SIGTERM");
      const forced = setTimeout(() => signal("SIGKILL"), 15_000);
      if (running()) await exited;
      clearTimeout(forced);
      signal("SIGKILL");
    },
  };
}

/** Wait until the URL answers at all. */
async function ready(url, child) {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    if (!child.running()) throw new Error(`${child.name} exited while starting`);
    try {
      await fetch(url, { signal: AbortSignal.timeout(2000) });
      return;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
  }
  throw new Error(`${child.name} did not start`);
}

export async function startStack() {
  const database = localDatabase(process.env.DATABASE_URL);
  const image = process.env.E2E_APP_IMAGE;
  const work = fs.mkdtempSync(path.join(os.tmpdir(), "e2e-"));
  const logFile = path.join(work, "stack.log");
  const log = fs.openSync(logFile, "a");
  const cleanups = [];
  const stop = async () => {
    for (const cleanup of cleanups.reverse()) await cleanup();
    fs.closeSync(log);
    fs.rmSync(work, { recursive: true, force: true });
  };
  const logs = () => fs.readFileSync(logFile, "utf8");

  try {
    const gmail = await fakeGmail();
    cleanups.push(gmail.close);
    const [appPort, workerPort, inspectorPort] = [
      await freePort(),
      await freePort(),
      await freePort(),
    ];
    const appUrl = `http://127.0.0.1:${appPort}`;
    const workerUrl = `http://127.0.0.1:${workerPort}`;
    const forwardToken = randomBytes(32).toString("hex");

    // Nothing is inherited from the developer's shell but what tools need.
    const base = { PATH: process.env.PATH, HOME: process.env.HOME };

    // The Worker, from a copy, so that no .dev.vars of the developer's applies.
    const worker = path.join(work, "tracker");
    for (const name of ["wrangler.jsonc", "src", "migrations"]) {
      fs.cpSync(path.join(root, "tracker", name), path.join(worker, name), { recursive: true });
    }
    const wrangler = path.join(root, "tracker", "node_modules", "wrangler", "bin", "wrangler.js");
    const workerEnv = {
      ...base,
      CI: "true",
      WRANGLER_SEND_METRICS: "false",
      CLOUDFLARE_CF_FETCH_ENABLED: "false",
      WRANGLER_LOG_PATH: path.join(work, "wrangler-logs"),
      WRANGLER_REGISTRY_PATH: path.join(work, "wrangler-registry"),
    };
    const persist = ["--persist-to", path.join(work, "d1")];
    await run(
      process.execPath,
      [wrangler, "d1", "migrations", "apply", "open-tracker", "--local", ...persist],
      { cwd: worker, env: workerEnv },
    );
    const tracker = start(
      "tracker",
      process.execPath,
      [
        wrangler, "dev", "--local", "--ip", "127.0.0.1", "--port", String(workerPort),
        "--inspector-port", String(inspectorPort), ...persist,
        "--var", `APP_URL:${appUrl}`,
        "--var", `TRACKING_FORWARD_TOKEN:${forwardToken}`,
      ],
      { cwd: worker, env: workerEnv, log },
    );
    cleanups.push(tracker.stop);

    const envFile = path.join(work, "empty.env");
    fs.writeFileSync(envFile, "");
    const settings = {
      DATABASE_URL: database,
      BASE_URL: appUrl,
      PORT: String(appPort),
      STORAGE_BACKEND: "local",
      GOOGLE_CLIENT_ID: "e2e",
      GOOGLE_CLIENT_SECRET: randomBytes(16).toString("hex"),
      JWT_SECRET: randomBytes(32).toString("hex"),
      FERNET_KEY: `${randomBytes(32).toString("base64url")}=`,
      SEND_DELAY_SECONDS: "0",
      TRACKING_BASE_URL: workerUrl,
      TRACKING_FORWARD_TOKEN: forwardToken,
      // The test opens an email right after it is sent, and that must count.
      TRACKING_IGNORE_WINDOW_SECONDS: "0",
      E2E_GMAIL_URL: gmail.url,
    };

    // How to run a command with the app's code and settings, in either mode.
    let appCommand;
    if (image) {
      const launcher = `${path.join(e2e, "launch_app.py")}:/srv/launch_app.py:ro`;
      const variables = Object.entries(settings).flatMap(([key, value]) => ["-e", `${key}=${value}`]);
      appCommand = (name, args) => [
        "docker",
        ["run", "--rm", "--network", "host", "--name", name, ...variables, "-v", launcher, image, ...args],
        { env: base },
      ];
    } else {
      const backend = path.join(root, "backend");
      const venv = path.join(backend, ".venv", "bin", "python");
      const python = process.env.E2E_PYTHON || (fs.existsSync(venv) ? venv : "python");
      const env = {
        ...base,
        ...settings,
        ENV_FILE: envFile,
        PYTHONPATH: backend,
        LOCAL_STORAGE_DIR: path.join(work, "storage"),
        STATIC_DIR: path.join(work, "static"),
      };
      appCommand = (_name, args) => {
        const resolved = args[0] === "python" ? [python, args.slice(1)] : [python, ["-m", ...args]];
        return [...resolved, { env, cwd: backend }];
      };
      // What the image does at build time.
      await run(
        "npm",
        ["run", "build", "--", "--outDir", path.join(work, "static"), "--emptyOutDir"],
        { cwd: path.join(root, "frontend"), env: { ...base, VITE_API_URL: "" } },
      );
    }
    const launcher = image ? "/srv/launch_app.py" : path.join(e2e, "launch_app.py");
    const container = `e2e-app-${process.pid}-${appPort}`;
    const once = async (args) => {
      const [command, commandArgs, options] = appCommand(`${container}-job`, args);
      return (await run(command, commandArgs, options)).stdout;
    };

    await once(["alembic", "upgrade", "head"]);
    const id = `e2e-${randomBytes(6).toString("hex")}`;
    const user = JSON.parse(await once(["python", launcher, "seed", id]));

    const [command, commandArgs, options] = appCommand(container, ["python", launcher]);
    const app = start("app", command, commandArgs, { ...options, log });
    if (image) cleanups.push(() => run("docker", ["rm", "-f", container]).catch(() => {}));
    cleanups.push(app.stop);

    await Promise.all([ready(`${appUrl}/health`, app), ready(workerUrl, tracker)]);
    return { appUrl, workerUrl, gmail, user, runId: id, logs, stop };
  } catch (error) {
    error.message += `\n--- stack log ---\n${logs()}`;
    await stop();
    throw error;
  }
}
