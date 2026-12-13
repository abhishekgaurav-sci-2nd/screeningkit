"""A correct solution to each standard-input task in each language. Used to prove the sandbox runs every language."""

SOLUTIONS = {
    "python": {
        "two-sum": '''import sys
d = sys.stdin.read().split()
n = int(d[0]); v = list(map(int, d[1:1 + n])); t = int(d[1 + n])
seen = {}
for i, x in enumerate(v):
    if t - x in seen:
        print(seen[t - x], i)
        break
    seen[x] = i
''',
        "balanced-brackets": '''import sys
s = sys.stdin.read().strip("\\n")
pairs = {")": "(", "]": "[", "}": "{"}
st = []
ok = True
for c in s:
    if c in "([{":
        st.append(c)
    elif c in pairs:
        if not st or st.pop() != pairs[c]:
            ok = False
            break
print("true" if ok and not st else "false")
''',
        "most-frequent": '''import sys
d = sys.stdin.read().split()
n = int(d[0]); words = d[1:1 + n]
counts = {}
for w in words:
    counts[w] = counts.get(w, 0) + 1
best = ""
for w in sorted(counts):
    if best == "" or counts[w] > counts[best]:
        best = w
print(best)
''',
    },
    "javascript": {
        "two-sum": '''const d = require("fs").readFileSync(0, "utf8").split(/\\s+/).filter(Boolean).map(Number);
const n = d[0], v = d.slice(1, 1 + n), t = d[1 + n]; const seen = new Map();
for (let i = 0; i < n; i++) { if (seen.has(t - v[i])) { console.log(seen.get(t - v[i]) + " " + i); break; } seen.set(v[i], i); }
''',
        "balanced-brackets": '''const s = require("fs").readFileSync(0, "utf8").replace(/\\n$/, "");
const p = { ")": "(", "]": "[", "}": "{" }; const st = []; let ok = true;
for (const c of s) { if ("([{".includes(c)) st.push(c); else if (p[c]) { if (st.pop() !== p[c]) { ok = false; break; } } }
console.log(ok && st.length === 0 ? "true" : "false");
''',
        "most-frequent": '''const d = require("fs").readFileSync(0, "utf8").split(/\\s+/).filter(Boolean);
const n = Number(d[0]); const c = {}; for (const w of d.slice(1, 1 + n)) c[w] = (c[w] || 0) + 1;
let best = ""; for (const w of Object.keys(c).sort()) { if (best === "" || c[w] > c[best]) best = w; }
console.log(best);
''',
    },
    "typescript": {
        "two-sum": '''declare const require: any;
const d: number[] = require("fs").readFileSync(0, "utf8").split(/\\s+/).filter(Boolean).map(Number);
const n: number = d[0]; const v: number[] = d.slice(1, 1 + n); const t: number = d[1 + n]; const seen = new Map<number, number>();
for (let i = 0; i < n; i++) { if (seen.has(t - v[i])) { console.log(seen.get(t - v[i]) + " " + i); break; } seen.set(v[i], i); }
''',
        "balanced-brackets": '''declare const require: any;
const s: string = require("fs").readFileSync(0, "utf8").replace(/\\n$/, "");
const p: { [k: string]: string } = { ")": "(", "]": "[", "}": "{" }; const st: string[] = []; let ok = true;
for (const c of s) { if ("([{".indexOf(c) >= 0) st.push(c); else if (p[c]) { if (st.pop() !== p[c]) { ok = false; break; } } }
console.log(ok && st.length === 0 ? "true" : "false");
''',
        "most-frequent": '''declare const require: any;
const d: string[] = require("fs").readFileSync(0, "utf8").split(/\\s+/).filter(Boolean);
const n: number = Number(d[0]); const c: { [k: string]: number } = {}; for (const w of d.slice(1, 1 + n)) c[w] = (c[w] || 0) + 1;
let best = ""; for (const w of Object.keys(c).sort()) { if (best === "" || c[w] > c[best]) best = w; }
console.log(best);
''',
    },
    "java": {
        "two-sum": '''import java.util.*;
public class Main { public static void main(String[] args) { Scanner in = new Scanner(System.in); int n = in.nextInt(); int[] v = new int[n];
  for (int i = 0; i < n; i++) v[i] = in.nextInt(); int t = in.nextInt(); Map<Integer, Integer> seen = new HashMap<>();
  for (int i = 0; i < n; i++) { Integer j = seen.get(t - v[i]); if (j != null) { System.out.println(j + " " + i); return; } seen.put(v[i], i); } } }
''',
        "balanced-brackets": '''import java.util.*;
public class Main { public static void main(String[] args) { Scanner in = new Scanner(System.in); String s = in.hasNextLine() ? in.nextLine() : "";
  Deque<Character> st = new ArrayDeque<>(); boolean ok = true;
  for (char c : s.toCharArray()) { if ("([{".indexOf(c) >= 0) st.push(c); else if (")]}".indexOf(c) >= 0) {
    char want = c == ')' ? '(' : c == ']' ? '[' : '{'; if (st.isEmpty() || st.pop() != want) { ok = false; break; } } }
  System.out.println(ok && st.isEmpty() ? "true" : "false"); } }
''',
        "most-frequent": '''import java.util.*;
public class Main { public static void main(String[] args) { Scanner in = new Scanner(System.in); int n = in.nextInt(); TreeMap<String, Integer> c = new TreeMap<>();
  for (int i = 0; i < n; i++) { String w = in.next(); c.merge(w, 1, Integer::sum); }
  String best = ""; int most = 0; for (Map.Entry<String, Integer> e : c.entrySet()) { if (e.getValue() > most) { most = e.getValue(); best = e.getKey(); } }
  System.out.println(best); } }
''',
    },
    "csharp": {
        "two-sum": '''using System; using System.Collections.Generic; using System.Linq;
public class Program { public static void Main() { int n = int.Parse(Console.ReadLine().Trim());
  int[] v = Console.ReadLine().Trim().Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).Select(int.Parse).ToArray(); int t = int.Parse(Console.ReadLine().Trim());
  var seen = new Dictionary<int, int>();
  for (int i = 0; i < n; i++) { if (seen.ContainsKey(t - v[i])) { Console.WriteLine(seen[t - v[i]] + " " + i); return; } seen[v[i]] = i; } } }
''',
        "balanced-brackets": '''using System; using System.Collections.Generic;
public class Program { public static void Main() { string s = Console.ReadLine() ?? ""; var st = new Stack<char>(); bool ok = true;
  foreach (char c in s) { if ("([{".IndexOf(c) >= 0) st.Push(c); else if (")]}".IndexOf(c) >= 0) {
    char want = c == ')' ? '(' : c == ']' ? '[' : '{'; if (st.Count == 0 || st.Pop() != want) { ok = false; break; } } }
  Console.WriteLine(ok && st.Count == 0 ? "true" : "false"); } }
''',
        "most-frequent": '''using System; using System.Collections.Generic; using System.Linq;
public class Program { public static void Main() { int n = int.Parse(Console.ReadLine().Trim()); string line = Console.ReadLine() ?? "";
  string[] words = line.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries).Take(n).ToArray(); var c = new Dictionary<string, int>();
  foreach (var w in words) { c[w] = c.ContainsKey(w) ? c[w] + 1 : 1; }
  string best = ""; int most = 0; foreach (var w in c.Keys.OrderBy(x => x, StringComparer.Ordinal)) { if (c[w] > most) { most = c[w]; best = w; } }
  Console.WriteLine(best); } }
''',
    },
    "cpp": {
        "two-sum": '''#include <bits/stdc++.h>
using namespace std;
int main() { int n; cin >> n; vector<int> v(n); for (int i = 0; i < n; i++) cin >> v[i]; int t; cin >> t; map<int, int> seen;
  for (int i = 0; i < n; i++) { auto it = seen.find(t - v[i]); if (it != seen.end()) { cout << it->second << " " << i << endl; return 0; } seen[v[i]] = i; } return 0; }
''',
        "balanced-brackets": '''#include <bits/stdc++.h>
using namespace std;
int main() { string s; getline(cin, s); vector<char> st; bool ok = true;
  for (char c : s) { if (c == '(' || c == '[' || c == '{') st.push_back(c); else if (c == ')' || c == ']' || c == '}') {
    char want = c == ')' ? '(' : c == ']' ? '[' : '{'; if (st.empty() || st.back() != want) { ok = false; break; } st.pop_back(); } }
  cout << (ok && st.empty() ? "true" : "false") << endl; return 0; }
''',
        "most-frequent": '''#include <bits/stdc++.h>
using namespace std;
int main() { int n; cin >> n; map<string, int> c; for (int i = 0; i < n; i++) { string w; cin >> w; c[w]++; }
  string best; int most = 0; for (auto &e : c) { if (e.second > most) { most = e.second; best = e.first; } }
  cout << best << endl; return 0; }
''',
    },
    "go": {
        "two-sum": '''package main

import (
	"bufio"
	"fmt"
	"os"
)

func main() {
	in := bufio.NewReader(os.Stdin)
	var n, t int
	fmt.Fscan(in, &n)
	v := make([]int, n)
	for i := 0; i < n; i++ {
		fmt.Fscan(in, &v[i])
	}
	fmt.Fscan(in, &t)
	seen := map[int]int{}
	for i := 0; i < n; i++ {
		if j, ok := seen[t-v[i]]; ok {
			fmt.Println(j, i)
			return
		}
		seen[v[i]] = i
	}
}
''',
        "balanced-brackets": '''package main

import (
	"bufio"
	"fmt"
	"os"
	"strings"
)

func main() {
	in := bufio.NewReader(os.Stdin)
	s, _ := in.ReadString('\\n')
	s = strings.TrimRight(s, "\\r\\n")
	st := []rune{}
	ok := true
	for _, c := range s {
		if c == '(' || c == '[' || c == '{' {
			st = append(st, c)
		} else if c == ')' || c == ']' || c == '}' {
			want := '{'
			if c == ')' {
				want = '('
			} else if c == ']' {
				want = '['
			}
			if len(st) == 0 || st[len(st)-1] != want {
				ok = false
				break
			}
			st = st[:len(st)-1]
		}
	}
	if ok && len(st) == 0 {
		fmt.Println("true")
	} else {
		fmt.Println("false")
	}
}
''',
        "most-frequent": '''package main

import (
	"bufio"
	"fmt"
	"os"
	"sort"
)

func main() {
	in := bufio.NewReader(os.Stdin)
	var n int
	fmt.Fscan(in, &n)
	c := map[string]int{}
	for i := 0; i < n; i++ {
		var w string
		fmt.Fscan(in, &w)
		c[w]++
	}
	keys := []string{}
	for k := range c {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	best, most := "", 0
	for _, k := range keys {
		if c[k] > most {
			most, best = c[k], k
		}
	}
	fmt.Println(best)
}
''',
    },
}
