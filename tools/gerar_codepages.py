# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gera rust/src/codepages.rs (bytes 0x80–0xFF → Unicode) a partir dos codecs do Python.

Uso: python3 tools/gerar_codepages.py   (rode de novo se acrescentar uma página de código)"""
from pathlib import Path

CODECS = ["cp437", "cp850", "cp852", "cp866", "cp1250", "cp1251", "cp1252", "cp1253", "cp1254", "cp1255",
          "cp1256", "latin-1"]
APELIDOS = {"latin-1": '"latin-1" | "latin1" | "iso-8859-1" | "iso8859-1"'}

out = ["// SPDX-License-Identifier: AGPL-3.0-or-later",
       "// Gerado por tools/gerar_codepages.py a partir dos codecs do Python: bytes 0x80–0xFF → caractere Unicode.",
       "// 0 = byte sem caractere na página de código (descartado, como o iconv -c).", ""]
nomes = []
for c in CODECS:
    t = []
    for b in range(128, 256):
        try:
            t.append(ord(bytes([b]).decode(c)))
        except UnicodeDecodeError:
            t.append(0)
    ident = c.upper().replace("-", "_")
    nomes.append((c, ident))
    out.append(f"static {ident}: [u32; 128] = [")
    out += ["    " + ", ".join(f"0x{x:04X}" for x in t[i:i + 16]) + "," for i in range(0, 128, 16)]
    out.append("];")
out += ["", "/// Tabela da página de código pelo nome do codec do Python (cp850, cp1252, latin-1...).",
        "pub fn tabela(nome: &str) -> Option<&'static [u32; 128]> {",
        "    match nome.to_ascii_lowercase().replace('_', \"-\").as_str() {"]
out += [f"        {APELIDOS.get(c, f'\"{c}\"')} => Some(&{i})," for c, i in nomes]
out += ["        _ => None,", "    }", "}"]
destino = Path(__file__).resolve().parent.parent / "rust" / "src" / "codepages.rs"
destino.write_text("\n".join(out) + "\n")
print(destino)
