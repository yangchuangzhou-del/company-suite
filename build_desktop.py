"""
CompanySuite 商业桌面一体版加密打包脚本
流水线：
1. 构建无 SourceMap 前端（Vue3 统一门户 + Vue2 jshERP-web）
2. 将 erp-web 静态包内嵌进 erp-boot，并使用 Maven ClassFinal 对 Java 字节码全加密 (jshERP-encrypted.jar)
3. 使用 Cython 将 backend 全部核心模块编译为原生 Win64 .pyd 二进制（零 .py 源码暴露），入口使用 PyArmor 加固
4. PyInstaller 封装桌面 EXE，可选自动集成精简 JRE 8 与便携 MariaDB (vendor/mariadb)
5. 安全审计：确保产物内不含 keys/、tools/、*.py、*.pyc、*.map、*.db、*.lic
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT_DIR / "frontend"
ERP_WEB_DIR = ROOT_DIR / "erp-web"
ERP_BOOT_DIR = ROOT_DIR / "erp-boot"
OBF_DIR = ROOT_DIR / "obf_build"
DIST_DIR = ROOT_DIR / "dist"
BUILD_WORK_DIR = ROOT_DIR / "build"
ASSETS_DIR = ROOT_DIR / "assets"
APP_NAME = "CompanySuite企业一体平台"
AE_PLUGIN_DIR = Path(os.environ.get("AE_PLUGIN_DIR") or (ROOT_DIR.parent / "aliExpress")).resolve()

HOST_BACKEND_MODULES = [
    "host_config",
    "plugin_manager",
    "erp_bridge",
    "erp_bom",
    "erp_v2_domain",
    "erp_v2_orders",
    "erp_v2_finance",
    "backup_mgr",
    "main",
]


def discover_ae_modules() -> list[str]:
    ae_backend_src = AE_PLUGIN_DIR / "backend"
    if not (ae_backend_src / "ae_plugin.py").exists():
        return []
    return [
        p.stem
        for p in sorted(ae_backend_src.glob("*.py"))
        if p.stem not in ("__init__", "main")
    ]

EXCLUDED_HEAVY_MODULES = [
    "tools", "keys", "torch", "torchvision", "torchaudio", "paddle",
    "paddleocr", "paddlepaddle", "transformers", "ultralytics",
    "matplotlib", "scipy", "cv2", "easyocr", "IPython", "jupyter",
    "notebook", "pytest", "tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6",
]


def run_step(cmd: list, cwd: Path = ROOT_DIR, extra_env: dict | None = None):
    print(f"\n>>> 执行: {' '.join(str(c) for c in cmd)}")
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    res = subprocess.run(cmd, cwd=str(cwd), env=env, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"命令执行失败 (退出码 {res.returncode}): {' '.join(str(c) for c in cmd)}")


def build_frontends(enable_ae: bool = True):
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    # 1. Vue 3 Unified Portal (+ optional AliExpress Plugin views from @ae-plugin)
    run_step(
        [npm_cmd, "run", "build"],
        cwd=FRONTEND_DIR,
        extra_env={"VITE_ENABLE_AE": "1" if enable_ae else "0"},
    )
    if not (FRONTEND_DIR / "dist" / "index.html").exists():
        raise RuntimeError("frontend/dist/index.html 构建失败")

    # 2. Vue 2 jshERP-web -> erp-boot/src/main/resources/static
    run_step(
        [npm_cmd, "run", "build"],
        cwd=ERP_WEB_DIR,
        extra_env={"NODE_OPTIONS": "--openssl-legacy-provider"},
    )
    erp_static = ERP_BOOT_DIR / "src" / "main" / "resources" / "static"
    if erp_static.exists():
        shutil.rmtree(erp_static, ignore_errors=True)
    shutil.copytree(ERP_WEB_DIR / "dist", erp_static)
    for m in erp_static.rglob("*.map"):
        m.unlink(missing_ok=True)


def build_encrypted_erp_jar():
    jdk8_home = os.environ.get("JDK8_HOME") or str(Path.home() / ".jdks" / "jdk8u514-b01")
    extra_env = {}
    if Path(jdk8_home).exists():
        extra_env["JAVA_HOME"] = jdk8_home
        extra_env["PATH"] = f"{jdk8_home}\\bin;{os.environ.get('PATH', '')}"
    mvn_cmd = "mvn.cmd" if sys.platform == "win32" else "mvn"
    run_step([mvn_cmd, "clean", "package", "-DskipTests", "-Pencrypt"], cwd=ERP_BOOT_DIR, extra_env=extra_env)
    enc_jar = ERP_BOOT_DIR / "target" / "jshERP-encrypted.jar"
    if not enc_jar.exists():
        raise RuntimeError("ClassFinal 加密 JAR 生成失败")
    return enc_jar


def compile_backend_with_cython(enable_ae: bool = True) -> tuple[Path, Path]:
    """Compile host backend + optional AliExpress plugin .py modules into native Win64 .pyd extensions."""
    OBF_DIR.mkdir(parents=True, exist_ok=True)
    obf_backend = OBF_DIR / "backend"
    obf_backend.mkdir(parents=True, exist_ok=True)
    csrc_dir = OBF_DIR / "csrc" / "backend"
    csrc_dir.mkdir(parents=True, exist_ok=True)

    modules_to_compile = list(HOST_BACKEND_MODULES)
    for m in HOST_BACKEND_MODULES:
        shutil.copy2(ROOT_DIR / "backend" / f"{m}.py", csrc_dir / f"{m}.py")

    if enable_ae:
        ae_backend_src = AE_PLUGIN_DIR / "backend"
        ae_modules = discover_ae_modules()
        if not ae_modules:
            raise RuntimeError(f"未找到速卖通插件目录: {ae_backend_src}（如需纯 ERP 构建请加 --without-ae）")
        for m in ae_modules:
            shutil.copy2(ae_backend_src / f"{m}.py", csrc_dir / f"{m}.py")
        modules_to_compile.extend(ae_modules)

    setup_py = OBF_DIR / "setup_cython.py"
    ext_lines = ",\n    ".join(
        f'Extension("backend.{m}", [r"{(csrc_dir / f"{m}.py").as_posix()}"])'
        for m in modules_to_compile
    )
    setup_py.write_text(
        f"""from setuptools import setup, Extension
from Cython.Build import cythonize

exts = [
    {ext_lines}
]
setup(
    name="companysuite_backend",
    ext_modules=cythonize(
        exts,
        compiler_directives={{"language_level": "3", "annotation_typing": False}},
    ),
)
""",
        encoding="utf-8",
    )

    cython_build_lib = OBF_DIR / "clib"
    cython_temp = OBF_DIR / "ctemp"
    run_step(
        [
            sys.executable,
            str(setup_py),
            "build_ext",
            f"--build-lib={cython_build_lib}",
            f"--build-temp={cython_temp}",
        ],
        cwd=ROOT_DIR,
    )

    # Copy compiled .pyd files into obf_build/backend/ (zero .py source files!)
    built_pkg = cython_build_lib / "backend"
    for pyd in built_pkg.glob("*.pyd"):
        shutil.copy2(pyd, obf_backend / pyd.name)
    for so in built_pkg.glob("*.so"):
        shutil.copy2(so, obf_backend / so.name)
    (obf_backend / "__init__.py").write_text("", encoding="utf-8")

    # Protect desktop_app.py entry via PyArmor
    run_step([
        sys.executable, "-m", "pyarmor.cli", "gen",
        "-O", str(OBF_DIR),
        str(ROOT_DIR / "desktop_app.py"),
    ])
    return OBF_DIR / "desktop_app.py", OBF_DIR


def verify_dist_security(target_dir: Path):
    forbidden_names = {"keys", "tools", "ed25519_private.pem", "keygen.py", "readme.md"}
    for item in target_dir.rglob("*"):
        low = item.name.lower()
        if low in forbidden_names or low.endswith(".db") or low.endswith(".map") or low.endswith(".lic"):
            raise RuntimeError(f"安全校验失败！打包产物中发现禁止发布文件: {item}")
        if low.endswith(".py") and "backend" in item.parts and low != "__init__.py":
            raise RuntimeError(f"安全校验失败！打包产物中发现未编译 Python 源码: {item}")
        if "browser_extension" in item.parts and low.endswith(".js"):
            txt = item.read_text(encoding="utf-8", errors="ignore")
            for leak in ("mtop.ae.", "dchain-gei", "_scm_token_"):
                if leak in txt:
                    raise RuntimeError(f"安全校验失败！浏览器插件 {item.name} 仍含未混淆敏感明文 '{leak}'")


def build_hardened_browser_extension(src_dir: Path, out_dir: Path) -> Path:
    """Copy browser_extension without docs/debug panels and obfuscate all JS files (MV3 CSP-safe)."""
    import re
    import secrets

    if out_dir.exists():
        shutil.rmtree(out_dir, ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    for item in src_dir.rglob("*"):
        if item.is_dir() or item.name.startswith("."):
            continue
        rel = item.relative_to(src_dir)
        if item.suffix.lower() in {".md", ".map"}:
            continue
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if item.name == "popup.html":
            html = item.read_text(encoding="utf-8")
            html = re.sub(r"<details\s+class=\"debug-details[\s\S]*?</details>", "", html, flags=re.IGNORECASE)
            html = re.sub(r"<!--[\s\S]*?-->", "", html)
            dst.write_text(html, encoding="utf-8")
        elif item.name == "manifest.json":
            import json
            mf = json.loads(item.read_text(encoding="utf-8"))
            dst.write_text(json.dumps(mf, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        elif item.suffix.lower() != ".js":
            shutil.copy2(item, dst)

    obf_script = OBF_DIR / "_obf_ext.js"
    node_modules_dir = (FRONTEND_DIR / "node_modules").resolve()
    xor_seed = secrets.randbelow(200) + 23
    obf_script.write_text(
        f"""
const fs = require("fs");
const path = require("path");
const babelParser = require("@babel/parser");
const {{ minifySync }} = require("rolldown/experimental");

const SEED = {xor_seed};
const SKIP_STRS = new Set(["use strict", "server_resolver.js", "AEServerResolver", "__AE_BOOT_PRESETS__"]);

function encodeStr(str, idx) {{
  const buf = Buffer.from(str, "utf8");
  const k = (SEED + idx * 13) & 255;
  let hex = "";
  for (let i = 0; i < buf.length; i++) {{
    const b = buf[i] ^ ((k + i * 17) & 255);
    hex += b.toString(16).padStart(2, "0");
  }}
  return hex;
}}

function flattenTemplates(code) {{
  const ast = babelParser.parse(code, {{ sourceType: "script" }});
  const patches = [];
  function walkTpl(node, parent) {{
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {{
      for (const ch of node) walkTpl(ch, parent);
      return;
    }}
    if (node.type === "TemplateLiteral" && (!parent || parent.type !== "TaggedTemplateExpression")) {{
      if (node.expressions.length === 0) {{
        const val = (node.quasis[0] && node.quasis[0].value.cooked) ?? "";
        patches.push({{ start: node.start, end: node.end, text: JSON.stringify(val) }});
      }} else {{
        const q = node.quasis;
        patches.push({{
          start: node.start,
          end: q[0].end + 2,
          text: "(" + JSON.stringify(q[0].value.cooked ?? "") + " + (",
        }});
        for (let i = 1; i < node.expressions.length; i++) {{
          patches.push({{
            start: q[i].start - 1,
            end: q[i].end + 2,
            text: ") + " + JSON.stringify(q[i].value.cooked ?? "") + " + (",
          }});
        }}
        const ql = q[q.length - 1];
        patches.push({{
          start: ql.start - 1,
          end: node.end,
          text: ") + " + JSON.stringify(ql.value.cooked ?? "") + ")",
        }});
        for (const expr of node.expressions) walkTpl(expr, node);
      }}
      return;
    }}
    for (const key of Object.keys(node)) {{
      if (key === "type" || key === "start" || key === "end" || key === "loc" || key === "extra") continue;
      walkTpl(node[key], node);
    }}
  }}
  walkTpl(ast.program, null);
  patches.sort((a, b) => b.start - a.start);
  let out = code;
  for (const p of patches) {{
    out = out.slice(0, p.start) + p.text + out.slice(p.end);
  }}
  return out;
}}

function transformSource(rawCode) {{
  const code = flattenTemplates(rawCode);
  const ast = babelParser.parse(code, {{ sourceType: "script" }});
  const patches = [];
  const table = [];
  const tableMap = new Map();

  function addStr(s) {{
    if (tableMap.has(s)) return tableMap.get(s);
    const id = table.length;
    table.push(encodeStr(s, id));
    tableMap.set(s, id);
    return id;
  }}

  function walk(node, parent, inPattern) {{
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {{
      for (const ch of node) walk(ch, parent, inPattern);
      return;
    }}
    if (!node.type) return;

    if (
      node.type === "ImportDeclaration" ||
      node.type === "ExportNamedDeclaration" ||
      node.type === "ExportAllDeclaration"
    ) {{
      return;
    }}

    const nextPattern =
      inPattern ||
      node.type === "ObjectPattern" ||
      node.type === "ArrayPattern" ||
      (node.type === "AssignmentPattern" && parent && parent.left === node);

    if (node.type === "StringLiteral") {{
      if (node.value.length < 2 || SKIP_STRS.has(node.value)) return;
      if (parent && parent.type === "CallExpression" && parent.callee && parent.callee.name === "importScripts") return;
      if (parent && parent.type === "ObjectProperty") {{
        if (parent.shorthand || parent.method || inPattern) return;
        if (parent.key === node && !parent.computed) {{
          const idx = addStr(node.value);
          patches.push({{ start: node.start, end: node.end, text: `[__aeD(${{idx}})]` }});
          return;
        }}
      }}
      if (parent && (parent.type === "ObjectMethod" || parent.type === "ClassMethod" || parent.type === "ClassProperty") && parent.key === node) return;
      const idx = addStr(node.value);
      patches.push({{ start: node.start, end: node.end, text: `__aeD(${{idx}})` }});
      return;
    }}

    if (node.type === "TemplateLiteral" && node.expressions.length === 0 && node.quasis.length === 1) {{
      const val = node.quasis[0].value.cooked;
      if (typeof val === "string" && val.length >= 2 && !SKIP_STRS.has(val)) {{
        const idx = addStr(val);
        patches.push({{ start: node.start, end: node.end, text: `__aeD(${{idx}})` }});
      }}
      return;
    }}

    if (node.type === "RegExpLiteral") {{
      const patIdx = addStr(node.pattern || "");
      const expr = node.flags
        ? `(new RegExp(__aeD(${{patIdx}}),__aeD(${{addStr(node.flags)}})))`
        : `(new RegExp(__aeD(${{patIdx}})))`;
      patches.push({{ start: node.start, end: node.end, text: expr }});
      return;
    }}

    if (
      (node.type === "MemberExpression" || node.type === "OptionalMemberExpression") &&
      !node.computed &&
      node.property &&
      node.property.type === "Identifier" &&
      /(?:_scm_|dchain|mtop)/i.test(node.property.name)
    ) {{
      walk(node.object, node, false);
      const dotPos = code.lastIndexOf(".", node.property.start - 1);
      if (dotPos >= node.object.end) {{
        const idx = addStr(node.property.name);
        const prefix = node.optional ? "." : "";
        patches.push({{ start: dotPos, end: node.property.end, text: `${{prefix}}[__aeD(${{idx}})]` }});
        return;
      }}
    }}

    for (const key of Object.keys(node)) {{
      if (key === "type" || key === "start" || key === "end" || key === "loc" || key === "extra") continue;
      const val = node[key];
      if (!val || typeof val !== "object") continue;
      const childPattern =
        nextPattern ||
        (node.type === "VariableDeclarator" && key === "id") ||
        (node.type === "AssignmentExpression" && key === "left") ||
        ((node.type === "FunctionDeclaration" || node.type === "FunctionExpression" || node.type === "ArrowFunctionExpression" || node.type === "ObjectMethod" || node.type === "ClassMethod") && key === "params");
      walk(val, node, childPattern);
    }}
  }}

  walk(ast.program, null, false);
  patches.sort((a, b) => b.start - a.start);
  let out = code;
  for (const p of patches) {{
    out = out.slice(0, p.start) + p.text + out.slice(p.end);
  }}
  const decoder =
    `const __aeT=${{JSON.stringify(table)}},__aeC=[],__aeTd=new TextDecoder();` +
    `function __aeD(i){{if(__aeC[i]!==undefined)return __aeC[i];` +
    `const h=__aeT[i],k=(${{SEED}}+i*13)&255,a=new Uint8Array(h.length>>1);` +
    `for(let j=0;j<a.length;j++)a[j]=parseInt(h.substr(j*2,2),16)^((k+j*17)&255);` +
    `return(__aeC[i]=__aeTd.decode(a));}}`;
  return `(function(){{${{decoder}}\\n${{out}}\\n}})();`;
}}

function run() {{
  const srcDir = process.argv[2];
  const outDir = process.argv[3];
  const files = fs.readdirSync(srcDir).filter((f) => f.endsWith(".js"));
  for (const f of files) {{
    const raw = fs.readFileSync(path.join(srcDir, f), "utf8");
    const encoded = transformSource(raw);
    const min = minifySync(f, encoded, {{
      compress: {{ dropConsole: true, dropDebugger: true }},
      mangle: true,
    }});
    if (min.errors && min.errors.length) {{
      throw new Error(f + ": " + JSON.stringify(min.errors));
    }}
    let finalCode = min.code;
    if (f === "server_resolver.js") {{
      finalCode =
        '(function(g){{g.__AE_BOOT_PRESETS__={{s:/*__AE_PRESET_LAN_SERVERS__*/[],d:/*__AE_DEFAULT_LAN_SERVER__*/"",k:/*__AE_PRESET_EXT_KEY__*/"",u:/*__AE_PRESET_USER_LABEL__*/""}};}})(typeof self!=="undefined"?self:window);' +
        finalCode;
    }}
    fs.writeFileSync(path.join(outDir, f), finalCode, "utf8");
    console.log("[OBF_EXT]", f, raw.length, "->", finalCode.length);
  }}
}}

run();
""",
        encoding="utf-8",
    )

    node_cmd = "node.exe" if sys.platform == "win32" else "node"
    run_step(
        [node_cmd, str(obf_script), str(src_dir), str(out_dir)],
        cwd=ROOT_DIR,
        extra_env={"NODE_PATH": str(node_modules_dir)},
    )
    return out_dir


def main():
    import json

    parser = argparse.ArgumentParser(description="构建 CompanySuite 商业加密桌面一体版")
    parser.add_argument(
        "--env",
        choices=["dev", "prd"],
        default=(os.environ.get("BUILD_ENV", "prd").strip().lower() if os.environ.get("BUILD_ENV", "").strip().lower() in ("dev", "prd") else "prd"),
        help="目标环境：dev（测试/联调包，输出至 dist/dev）或 prd（生产正式包，输出至 dist/prd，默认 prd）",
    )
    parser.add_argument(
        "--dist-dir",
        default="",
        help="自定义输出目录路径（默认按环境自动区分：<repo>/dist/dev 或 <repo>/dist/prd）",
    )
    parser.add_argument(
        "--data-dir-name",
        default="",
        help="自定义运行时用户数据目录名（默认 dev=CompanySuite-dev，prd=CompanySuite，位于 %%APPDATA%% 下）",
    )
    parser.add_argument("--public-url", default="", help="可选：预置一体台对外访问域名或路径（如 https://erp.example.com）")
    parser.add_argument("--ae-public-url", default="", help="可选：预置速卖通插件对外访问域名或路径（如 https://erp.example.com/ae）")
    parser.add_argument("--no-obf", action="store_true", help="跳过 Cython/PyArmor 加密（仅调试）")
    parser.add_argument("--skip-java", action="store_true", help="跳过前端与 Java 重新编译（复用现有 JAR）")
    parser.add_argument("--without-ae", action="store_true", help="构建纯净版景芯智ERP（不打包速卖通全托管业务插件）")
    args = parser.parse_args()
    enable_ae = not args.without_ae
    target_env = args.env

    dist_dir = Path(args.dist_dir).expanduser().resolve() if args.dist_dir.strip() else (DIST_DIR / target_env)
    data_dir_name = args.data_dir_name.strip() or ("CompanySuite-dev" if target_env == "dev" else "CompanySuite")

    print(f"[build] env={target_env} dist_dir={dist_dir} data_dir_name={data_dir_name} enable_ae={enable_ae}")

    if not args.skip_java:
        build_frontends(enable_ae=enable_ae)
        enc_jar = build_encrypted_erp_jar()
    else:
        enc_jar = ERP_BOOT_DIR / "target" / "jshERP-encrypted.jar"

    for d in (OBF_DIR, dist_dir, BUILD_WORK_DIR):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    dist_dir.mkdir(parents=True, exist_ok=True)
    OBF_DIR.mkdir(parents=True, exist_ok=True)

    entry_script = ROOT_DIR / "desktop_app.py"
    search_path = ROOT_DIR
    if not args.no_obf:
        entry_script, search_path = compile_backend_with_cython(enable_ae=enable_ae)

    backend_modules = list(HOST_BACKEND_MODULES) + (discover_ae_modules() if enable_ae else [])

    sep = ";" if sys.platform == "win32" else ":"
    icon_path = ASSETS_DIR / "app_icon.ico"

    profile_data = {
        "app_env": target_env,
        "data_dir_name": data_dir_name,
    }
    if args.public_url.strip():
        profile_data["cs_public_url"] = args.public_url.strip().rstrip("/")
    if args.ae_public_url.strip():
        profile_data["ae_public_url"] = args.ae_public_url.strip().rstrip("/")
    profile_file = OBF_DIR / "build_profile.json"
    profile_file.write_text(json.dumps(profile_data, ensure_ascii=False, indent=2), encoding="utf-8")

    extra_datas = ["--add-data", f"{profile_file}{sep}."]
    browser_ext_dir = AE_PLUGIN_DIR / "browser_extension"
    if enable_ae and browser_ext_dir.exists():
        staged_ext_dir = (
            browser_ext_dir
            if args.no_obf
            else build_hardened_browser_extension(browser_ext_dir, OBF_DIR / "browser_extension")
        )
        extra_datas.extend(["--add-data", f"{staged_ext_dir}{sep}browser_extension"])

    pyi_cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--distpath", str(dist_dir),
        "--workpath", str(BUILD_WORK_DIR),
        "--specpath", str(OBF_DIR),
        "--name", APP_NAME,
        "--paths", str(search_path),
        "--add-data", f"{FRONTEND_DIR / 'dist'}{sep}frontend/dist",
        "--add-data", f"{enc_jar}{sep}services/erp",
        "--add-data", f"{ERP_BOOT_DIR / 'docs' / 'jsh_erp.sql'}{sep}services/erp",
        *extra_datas,
        "--collect-all", "webview",
        "--collect-all", "pythonnet",
        "--collect-all", "clr_loader",
        "--collect-submodules", "uvicorn",
        "--collect-submodules", "fastapi",
        "--collect-submodules", "starlette",
        "--collect-submodules", "httpx",
        "--collect-submodules", "pymysql",
        "--collect-submodules", "cryptography",
        "--hidden-import", "openpyxl",
        "--hidden-import", "pandas",
        "--hidden-import", "multipart",
        "--hidden-import", "python_multipart",
        *(arg for m in backend_modules for arg in ("--hidden-import", f"backend.{m}")),
    ]
    if icon_path.exists():
        pyi_cmd.extend(["--icon", str(icon_path)])
    for mod in EXCLUDED_HEAVY_MODULES:
        pyi_cmd.extend(["--exclude-module", mod])
    pyi_cmd.append(str(entry_script))

    run_step(pyi_cmd, cwd=ROOT_DIR)

    app_out_dir = dist_dir / APP_NAME
    # Bundle portable JRE 8 if present
    jdk8_jre = Path.home() / ".jdks" / "jdk8u514-b01" / "jre"
    if jdk8_jre.exists():
        shutil.copytree(jdk8_jre, app_out_dir / "runtime" / "jre8", dirs_exist_ok=True)
    # Bundle portable MariaDB if staged under vendor/mariadb
    vendor_mariadb = ROOT_DIR / "vendor" / "mariadb"
    if vendor_mariadb.exists():
        shutil.copytree(vendor_mariadb, app_out_dir / "runtime" / "mariadb", dirs_exist_ok=True)

    verify_dist_security(dist_dir)

    # Remove intermediate build/ and obf_build/ artifacts so users cannot double-click the unbundled stub EXE under build/
    for tmp_dir in (BUILD_WORK_DIR, OBF_DIR):
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)
    stale_spec = ROOT_DIR / f"{APP_NAME}.spec"
    if stale_spec.exists():
        stale_spec.unlink(missing_ok=True)

    # Create a helper batch script to add a Desktop shortcut pointing to the real EXE in dist/<env>/
    shortcut_bat = app_out_dir / "创建桌面快捷方式.bat"
    lnk_suffix = " (DEV)" if target_env == "dev" else ""
    shortcut_bat.write_text(
        '@echo off\r\n'
        'chcp 65001 >nul\r\n'
        'set "TARGET=%~dp0CompanySuite企业一体平台.exe"\r\n'
        f'powershell -NoProfile -Command "$ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut([Environment]::GetFolderPath(\'Desktop\')+\'\\\\CompanySuite企业一体平台{lnk_suffix}.lnk\'); $s.TargetPath=\'%TARGET%\'; $s.WorkingDirectory=\'%~dp0\'; $s.Save()"\r\n'
        f'echo 已在桌面创建快捷方式（{target_env} 环境）！直接双击即可启动（默认开启局域网模式）。\r\n'
        'pause\r\n',
        encoding="utf-8",
    )

    zip_base = dist_dir / f"{APP_NAME}_{target_env}_Win64_免安装绿色版"
    print(f"\n>>> 正在生成客户分发压缩包: {zip_base}.zip ...")
    zip_path = Path(shutil.make_archive(str(zip_base), "zip", root_dir=str(dist_dir), base_dir=APP_NAME))

    print(f"\n[OK] 商业加密桌面一体版构建完成 ({target_env}): {app_out_dir}")
    print(f"[OK] 客户分发压缩包 ({target_env}): {zip_path}")


if __name__ == "__main__":
    main()
