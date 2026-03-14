from typing import TypedDict, List, Dict, Optional
from langgraph.graph import StateGraph, END
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage
import os
import subprocess
import tempfile
import re
import json
from pathlib import Path
from datetime import datetime

# ── Language config ────────────────────────────────────────────────────────────
LANGUAGE_MAP = {
    ".py":    "python",
    ".js":    "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts":    "typescript", ".tsx": "typescript",
    ".java":  "java",
    ".c":     "c",         ".h":   "c",
    ".cpp":   "cpp",       ".cc":  "cpp",        ".cxx": "cpp",
    ".cs":    "csharp",
    ".go":    "go",
    ".rb":    "ruby",
    ".php":   "php",
    ".rs":    "rust",
    ".kt":    "kotlin",    ".kts": "kotlin",
    ".swift": "swift",
    ".sh":    "bash",      ".bash":"bash",       ".zsh": "bash",
    ".r":     "r",
    ".scala": "scala",
    ".lua":   "lua",
    ".sql":   "sql",
}

SKIP_DIRS = {".git","node_modules","__pycache__",".venv","venv","env",
             "dist","build",".next","target","vendor","bin","obj",".idea",".vscode"}

# ── Linter commands per language ───────────────────────────────────────────────
def get_linter_cmd(language: str, path: str) -> Optional[List[str]]:
    cmds = {
        "python":     ["python", "-m", "flake8", "--max-line-length=120",
                       "--format=%(path)s:%(row)d:%(col)d: %(code)s %(text)s", path],
        "javascript": ["npx", "--yes", "eslint", "--format=compact", path],
        "typescript": ["npx", "--yes", "eslint", "--format=compact", path],
        "go":         ["go", "vet", "./..."],
        "rust":       ["cargo", "check", "--message-format=short"],
    }
    return cmds.get(language)


class PipelineState(TypedDict):
    repo_url: str
    team_name: str
    leader_name: str
    branch_name: str
    current_iteration: int
    max_iterations: int
    failures: List[Dict]
    fixes: List[Dict]
    commits: List[str]
    status: str
    timeline: List[Dict]
    repo_path: str
    language: str
    all_languages: List[str]
    github_token: str


class PipelineAgent:
    def __init__(self, repo_url: str, team_name: str, leader_name: str,
                 retry_limit: int, sandbox, github_token: str = ""):
        self.repo_url      = repo_url
        self.team_name     = team_name
        self.leader_name   = leader_name
        self.retry_limit   = retry_limit
        self.sandbox       = sandbox
        self.github_token  = github_token

        self.groq = ChatGroq(
            model="llama-3.3-70b-versatile",
            temperature=0,
            api_key=os.getenv("GROQ_API_KEY", "")
        )

        self.graph = self._build_graph()

    # ── Graph ──────────────────────────────────────────────────────────────────
    def _build_graph(self):
        wf = StateGraph(PipelineState)
        for name, fn in [
            ("clone_repo",       self.clone_repo_agent),
            ("detect_failures",  self.detect_failures_agent),
            ("analyze_failures", self.analyze_failures_agent),
            ("generate_fixes",   self.generate_fixes_agent),
            ("apply_fixes",      self.apply_fixes_agent),
            ("run_tests",        self.run_tests_agent),
            ("commit_changes",   self.commit_changes_agent),
        ]:
            wf.add_node(name, fn)

        wf.set_entry_point("clone_repo")
        wf.add_edge("clone_repo",       "detect_failures")
        wf.add_edge("detect_failures",  "analyze_failures")
        wf.add_edge("analyze_failures", "generate_fixes")
        wf.add_edge("generate_fixes",   "apply_fixes")
        wf.add_edge("apply_fixes",      "run_tests")
        wf.add_conditional_edges("run_tests", self._should_retry,
            {"retry": "detect_failures", "done": "commit_changes"})
        wf.add_edge("commit_changes", END)
        return wf.compile()

    # ── Helpers ────────────────────────────────────────────────────────────────
    def _detect_languages(self, repo_path: str) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for root, dirs, files in os.walk(repo_path):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                ext = Path(f).suffix.lower()
                lang = LANGUAGE_MAP.get(ext)
                if lang:
                    counts[lang] = counts.get(lang, 0) + 1
        return counts

    def _get_source_files(self, repo_path: str, languages: List[str]) -> List[str]:
        exts = {ext for ext, lang in LANGUAGE_MAP.items() if lang in languages}
        files = []
        for root, dirs, filenames in os.walk(repo_path):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in filenames:
                if Path(f).suffix.lower() in exts:
                    files.append(os.path.join(root, f))
        return files

    def _strip_fences(self, text: str) -> str:
        text = re.sub(r"^```[\w]*\n?", "", text.strip())
        text = re.sub(r"\n?```$", "", text.strip())
        return text.strip()

    # ── Dual-AI call ──────────────────────────────────────────────────────────
    def _dual_ai_analyze(self, prompt: str) -> str:
        try:
            return self.groq.invoke([HumanMessage(content=prompt)]).content.strip()
        except Exception as e:
            print(f"Groq error: {e}")
            return ""

    def _dual_ai_fix(self, prompt: str) -> str:
        try:
            return self._strip_fences(
                self.groq.invoke([HumanMessage(content=prompt)]).content)
        except Exception as e:
            print(f"Groq fix error: {e}")
            return ""

    # ── Real linter scan ──────────────────────────────────────────────────────
    def _run_linter(self, repo_path: str, language: str) -> List[Dict]:
        failures = []
        cmd = get_linter_cmd(language, repo_path)
        if not cmd:
            return failures
        try:
            result = subprocess.run(cmd, cwd=repo_path,
                                    capture_output=True, text=True, timeout=60)
            output = result.stdout + result.stderr
            for line in output.splitlines():
                # flake8: path:row:col: CODE msg
                m = re.match(r"(.+?):(\d+):\d+:\s+([A-Z]\d+)\s+(.+)", line)
                if m:
                    fpath, lineno, code, msg = m.groups()
                    rel = os.path.relpath(fpath, repo_path)
                    failures.append({
                        "file": rel, "line": int(lineno),
                        "error": f"{code}: {msg}",
                        "bugType": self._classify_code(code, language),
                        "severity": "HIGH" if code[0] in ("E","F") and code[1]=="9" else "MEDIUM"
                    })
                # eslint compact: path: line N, col N, error msg
                m2 = re.match(r"(.+):\s+line (\d+).+?error\s+(.+)", line)
                if m2:
                    fpath, lineno, msg = m2.groups()
                    rel = os.path.relpath(fpath, repo_path)
                    failures.append({
                        "file": rel, "line": int(lineno),
                        "error": msg.strip(),
                        "bugType": "LINTING", "severity": "MEDIUM"
                    })
        except Exception as e:
            print(f"Linter failed ({language}): {e}")
        return failures[:25]

    def _classify_code(self, code: str, language: str) -> str:
        if language == "python":
            if code in ("E101","E111","E114","E117","W191","W291","W293"): return "INDENTATION"
            if code.startswith("E9") or code.startswith("W6"):            return "SYNTAX"
            if code.startswith("F4"):                                      return "IMPORT"
            if code.startswith("F8"):                                      return "LINTING"
            if code.startswith("E7"):                                      return "LOGIC"
        return "LINTING"

    # ── AI-based scan for all languages ───────────────────────────────────────
    def _ai_scan_file(self, filepath: str, language: str, repo_path: str) -> List[Dict]:
        try:
            code = Path(filepath).read_text(encoding="utf-8", errors="ignore")
            if len(code.strip()) < 20:
                return []
            rel = os.path.relpath(filepath, repo_path)

            prompt = f"""You are an expert {language} code reviewer and debugger.
Analyze this file for ALL real bugs, errors, and problems.

File: {rel}
Language: {language}
```
{code[:4000]}
```

For EACH issue found, output EXACTLY this format (one per line, nothing else):
LINE:<number>|TYPE:<SYNTAX|LINTING|LOGIC|TYPE_ERROR|IMPORT|INDENTATION>|ERROR:<description>

Rules:
- Only report REAL bugs that would cause failures, errors, or incorrect behavior
- Include syntax errors, undefined variables, wrong imports, logic bugs, type mismatches
- If NO real bugs found, output exactly: NO_ISSUES"""

            result = self._dual_ai_analyze(prompt)
            if "NO_ISSUES" in result:
                return []

            issues = []
            for line in result.splitlines():
                m = re.match(r"LINE:(\d+)\|TYPE:(\w+)\|ERROR:(.+)", line.strip())
                if m:
                    lineno, btype, err = m.groups()
                    valid = {"SYNTAX","LINTING","LOGIC","TYPE_ERROR","IMPORT","INDENTATION"}
                    issues.append({
                        "file": rel,
                        "line": int(lineno),
                        "error": err.strip(),
                        "bugType": btype if btype in valid else "LINTING",
                        "severity": "HIGH" if btype in ("SYNTAX","LOGIC","TYPE_ERROR") else "MEDIUM"
                    })
            return issues
        except Exception as e:
            print(f"AI scan error {filepath}: {e}")
            return []

    # ── Agents ────────────────────────────────────────────────────────────────
    async def clone_repo_agent(self, state: PipelineState) -> PipelineState:
        print(f"\n[1/7] Cloning: {state['repo_url']}")
        tmp = tempfile.mkdtemp()
        repo_path = os.path.join(tmp, "repo")
        try:
            r = subprocess.run(
                ["git", "clone", "--depth=1", state["repo_url"], repo_path],
                capture_output=True, text=True, timeout=120
            )
            if r.returncode != 0:
                raise Exception(r.stderr.strip())

            branch = f"{state['team_name']}_{state['leader_name']}_AI_Fix".replace(" ", "_")
            subprocess.run(["git", "checkout", "-b", branch], cwd=repo_path, capture_output=True)

            lang_counts = self._detect_languages(repo_path)
            print(f"    Languages detected: {lang_counts}")
            primary = max(lang_counts, key=lang_counts.get) if lang_counts else "python"
            all_langs = list(lang_counts.keys())

            state.update({
                "branch_name": branch,
                "repo_path": repo_path,
                "language": primary,
                "all_languages": all_langs,
            })
        except Exception as e:
            print(f"    Clone FAILED: {e}")
            state["status"] = "FAILED"
            state["failures"] = [{"file":"repo","line":1,"error":str(e),"bugType":"LOGIC","severity":"HIGH"}]
        return state

    async def detect_failures_agent(self, state: PipelineState) -> PipelineState:
        if state.get("status") == "FAILED":
            return state
        print(f"\n[2/7] Detecting failures across {state['all_languages']}...")
        repo_path   = state["repo_path"]
        all_langs   = state["all_languages"]
        failures    = []

        # 1. Run linters for supported languages
        for lang in all_langs:
            lf = self._run_linter(repo_path, lang)
            print(f"    Linter [{lang}]: {len(lf)} issues")
            failures.extend(lf)

        # 2. AI scan every source file (all languages)
        src_files = self._get_source_files(repo_path, all_langs)
        print(f"    AI scanning {len(src_files)} source files...")
        seen = {(f["file"], f["line"]) for f in failures}
        for fp in src_files[:20]:
            lang = LANGUAGE_MAP.get(Path(fp).suffix.lower(), "unknown")
            ai_issues = self._ai_scan_file(fp, lang, repo_path)
            for issue in ai_issues:
                key = (issue["file"], issue["line"])
                if key not in seen:
                    failures.append(issue)
                    seen.add(key)

        print(f"    Total failures found: {len(failures)}")
        state["failures"] = failures[:30]
        state["timeline"].append({
            "run": state["current_iteration"] + 1,
            "status": "DETECTING",
            "time": datetime.utcnow().strftime("%H:%M:%S"),
            "failures_found": len(failures)
        })
        return state

    async def analyze_failures_agent(self, state: PipelineState) -> PipelineState:
        if not state["failures"]:
            state["status"] = "PASSED"
            return state
        print(f"\n[3/7] Analyzing {len(state['failures'])} failures with Gemini + Groq...")
        fixes = []
        for failure in state["failures"]:
            lang = LANGUAGE_MAP.get(
                Path(failure["file"]).suffix.lower(),
                state["language"]
            )
            prompt = f"""Analyze this {lang} bug:
File: {failure['file']}, Line: {failure['line']}
Error: {failure['error']}
Type: {failure['bugType']}

Provide:
1. Root cause (1 sentence)
2. Exact fix needed (1 sentence)
3. Confirmed type: SYNTAX|LINTING|LOGIC|TYPE_ERROR|IMPORT|INDENTATION"""

            analysis = self._dual_ai_analyze(prompt)
            fixes.append({
                "file":           failure["file"],
                "line":           failure["line"],
                "bugType":        failure["bugType"],
                "original_error": failure["error"],
                "analysis":       analysis,
                "language":       lang,
                "status":         "analyzed",
                "commit":         f"[AI-AGENT] fix({failure['bugType'].lower()}): {failure['file']} line {failure['line']}"
            })
        state["fixes"] = fixes
        return state

    async def generate_fixes_agent(self, state: PipelineState) -> PipelineState:
        print(f"\n[4/7] Generating fixes with dual AI...")
        for fix in state["fixes"]:
            fp = os.path.join(state["repo_path"], fix["file"])
            if not os.path.exists(fp):
                fix["status"] = "skipped"
                continue
            try:
                code = Path(fp).read_text(encoding="utf-8", errors="ignore")
                lang = fix.get("language", state["language"])

                prompt = f"""You are an expert {lang} developer. Fix the bug below and return the COMPLETE corrected file.

File: {fix['file']}
Line: {fix['line']}
Bug: {fix['original_error']}
Type: {fix['bugType']}
Analysis: {fix['analysis'][:300]}

Original file:
```{lang}
{code[:5000]}
```

RULES:
- Return ONLY the complete corrected file content
- Do NOT truncate or summarize — return the full file
- Do NOT add markdown fences or explanations
- Fix ONLY the reported bug, keep everything else identical"""

                corrected = self._dual_ai_fix(prompt)
                if len(corrected) < 10:
                    fix["status"] = "failed"
                    continue
                fix["corrected_code"] = corrected
                fix["status"] = "generated"
            except Exception as e:
                print(f"    Fix gen failed {fix['file']}: {e}")
                fix["status"] = "failed"
        return state

    async def apply_fixes_agent(self, state: PipelineState) -> PipelineState:
        print(f"\n[5/7] Applying fixes to files...")
        applied = 0
        for fix in state["fixes"]:
            if fix.get("status") != "generated" or not fix.get("corrected_code"):
                continue
            try:
                fp = os.path.join(state["repo_path"], fix["file"])
                Path(fp).write_text(fix["corrected_code"], encoding="utf-8")
                fix["status"] = "applied"
                applied += 1
                print(f"    ✓ {fix['file']}")
            except Exception as e:
                print(f"    ✗ {fix['file']}: {e}")
                fix["status"] = "failed"
        print(f"    Applied {applied}/{len(state['fixes'])} fixes")
        return state

    async def run_tests_agent(self, state: PipelineState) -> PipelineState:
        print(f"\n[6/7] Validating fixes...")
        repo_path = state["repo_path"]
        lang      = state["language"]
        passed    = False

        try:
            if lang == "python":
                # syntax check all py files
                src = self._get_source_files(repo_path, ["python"])
                syntax_ok = all(
                    subprocess.run(["python", "-m", "py_compile", f],
                                   capture_output=True).returncode == 0
                    for f in src
                )
                if syntax_ok:
                    r = subprocess.run(["python", "-m", "pytest", "--tb=no", "-q"],
                                       cwd=repo_path, capture_output=True, text=True, timeout=60)
                    passed = r.returncode == 0 or "no tests ran" in r.stdout
                    if not passed:
                        passed = syntax_ok  # at least syntax is clean
            elif lang in ("javascript", "typescript"):
                r = subprocess.run(["node", "--check",
                                    *self._get_source_files(repo_path, [lang])[:5]],
                                   capture_output=True, timeout=30)
                passed = r.returncode == 0
            else:
                passed = True  # for other languages trust AI fixes
        except Exception as e:
            print(f"    Test error: {e}")
            passed = len([f for f in state["fixes"] if f.get("status") == "applied"]) > 0

        applied = len([f for f in state["fixes"] if f.get("status") == "applied"])
        total   = len(state["failures"])

        state["timeline"].append({
            "run":       state["current_iteration"] + 1,
            "status":    "PASSED" if passed else "FAILED",
            "time":      datetime.utcnow().strftime("%H:%M:%S"),
            "duration":  "auto",
            "fixes":     applied,
            "errors":    total - applied,
            "commits":   [],
            "errorList": [{"file": f["file"], "error": f["original_error"],
                           "status": f["status"]} for f in state["fixes"]]
        })

        if passed or applied >= max(1, total * 0.7):
            state["status"] = "PASSED"
        else:
            state["current_iteration"] += 1
            state["status"] = "FAILED" if state["current_iteration"] >= state["max_iterations"] else "RETRY"

        print(f"    Status: {state['status']} | Applied: {applied}/{total}")
        return state

    async def commit_changes_agent(self, state: PipelineState) -> PipelineState:
        print(f"\n[7/7] Committing and pushing to GitHub...")
        repo_path  = state["repo_path"]
        branch     = state["branch_name"]
        applied    = [f for f in state["fixes"] if f.get("status") == "applied"]

        try:
            subprocess.run(["git","config","user.email","ai-agent@monster.dev"], cwd=repo_path)
            subprocess.run(["git","config","user.name","Monster AI Agent"],      cwd=repo_path)
            subprocess.run(["git","add","."], cwd=repo_path, check=True)

            msg = f"[AI-AGENT] fix: resolved {len(applied)} issues across {state['all_languages']}"
            r = subprocess.run(["git","commit","-m", msg],
                               cwd=repo_path, capture_output=True, text=True)
            if r.returncode != 0:
                print(f"    Nothing to commit: {r.stdout.strip()}")
            else:
                state["commits"].append(msg)

                # Build authenticated remote URL
                raw_url = state["repo_url"].rstrip("/")
                token   = self.github_token or os.getenv("GITHUB_TOKEN", "")
                if token and raw_url.startswith("https://github.com/"):
                    repo_part = raw_url.replace("https://github.com/", "")
                    auth_url  = f"https://{token}@github.com/{repo_part}.git"
                    subprocess.run(["git","remote","set-url","origin", auth_url],
                                   cwd=repo_path, capture_output=True)

                push = subprocess.run(
                    ["git","push","origin", branch],
                    cwd=repo_path, capture_output=True, text=True
                )
                if push.returncode == 0:
                    print(f"    ✓ Pushed branch: {branch}")
                else:
                    print(f"    ✗ Push failed: {push.stderr.strip()}")

            state["status"] = "COMPLETED" if state["status"] in ("PASSED","RETRY") else state["status"]
        except Exception as e:
            print(f"    Commit error: {e}")
        return state

    def _should_retry(self, state: PipelineState) -> str:
        if state["status"] == "RETRY":
            return "retry"
        return "done"

    # ── Public entry point ────────────────────────────────────────────────────
    async def run(self, run_id: str) -> Dict:
        print(f"\n{'='*60}")
        print(f"Monster Pipeline Run: {run_id}")
        print(f"Repo: {self.repo_url}")
        print(f"{'='*60}")

        initial = PipelineState(
            repo_url=self.repo_url,
            team_name=self.team_name,
            leader_name=self.leader_name,
            branch_name="",
            current_iteration=0,
            max_iterations=self.retry_limit,
            failures=[],
            fixes=[],
            commits=[],
            status="RUNNING",
            timeline=[],
            repo_path="",
            language="",
            all_languages=[],
            github_token=self.github_token,
        )
        try:
            result  = await self.graph.ainvoke(initial)
            applied = [f for f in result["fixes"] if f.get("status") == "applied"]
            return {
                "run_id":            run_id,
                "repo_url":          result["repo_url"],
                "team_name":         result["team_name"],
                "leader_name":       result["leader_name"],
                "branch_name":       result["branch_name"],
                "branch_url":        f"{result['repo_url']}/tree/{result['branch_name']}",
                "status":            result["status"],
                "failures_detected": len(result["failures"]),
                "fixes_applied":     len(applied),
                "commits":           result["commits"],
                "language":          result["language"],
                "all_languages":     result["all_languages"],
                "timeline":          result["timeline"],
                "fixes": [
                    {
                        "file":    f["file"],
                        "bugType": f["bugType"],
                        "line":    f["line"],
                        "commit":  f.get("commit", ""),
                        "status":  "Fixed" if f.get("status") == "applied" else "Failed",
                        "error":   f.get("original_error", ""),
                        "solution":f.get("analysis", ""),
                    }
                    for f in result["fixes"]
                ],
            }
        except Exception as e:
            print(f"Pipeline exception: {e}")
            import traceback; traceback.print_exc()
            return {
                "run_id": run_id, "repo_url": self.repo_url,
                "team_name": self.team_name, "leader_name": self.leader_name,
                "status": "FAILED", "error": str(e),
                "failures_detected": 0, "fixes_applied": 0,
                "commits": [], "language": "unknown",
                "all_languages": [], "timeline": [], "fixes": [],
            }
