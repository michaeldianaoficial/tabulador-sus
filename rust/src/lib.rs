// SPDX-License-Identifier: AGPL-3.0-or-later
//! `tabsus._dbc`: leitura dos arquivos DBC/DBF do DATASUS.
//!
//! DBC = cabeçalho DBF + CRC32 (4 bytes) + registros comprimidos (PKWare DCL "implode").
//! A saída é texto tabulado em UTF-8 (escapes `\\`, `\t`, `\n`, `\r`; nulo = `\N`), lido depois pelo DuckDB.
//!
//! Especificação de colunas (`spec`): lista separada por vírgulas; cada item é
//!   `CAMPO:TIPO`, com TIPO = t texto | z texto, só zeros => nulo (CID) | s smallint | i integer | b bigint
//!                             n numérico | d data AAAAMMDD | B booleano 0/1,
//!   ou `=VALOR` (constante). Campo inexistente => nulo; valor inválido para o tipo => nulo, e é contado.

mod blast;
mod codepages;

use pyo3::exceptions::{PyOSError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{BufWriter, Write};

struct Campo {
    nome: String,
    tipo: u8,
    tamanho: usize,
    decimais: u8,
    deslocamento: usize,
}

struct Dbf {
    buf: Vec<u8>,
    nreg: usize,
    hlen: usize,
    rlen: usize,
    campos: Vec<Campo>,
}

enum Erro {
    Arquivo(String),
    Formato(String),
}

impl From<Erro> for PyErr {
    fn from(e: Erro) -> PyErr {
        match e {
            Erro::Arquivo(m) => PyOSError::new_err(m),
            Erro::Formato(m) => PyValueError::new_err(m),
        }
    }
}

fn u16le(b: &[u8], i: usize) -> usize {
    u16::from_le_bytes([b[i], b[i + 1]]) as usize
}

/// Conteúdo de um DBF completo (cabeçalho + registros); DBC é descomprimido.
fn carregar(caminho: &str) -> Result<Vec<u8>, Erro> {
    let bruto = fs::read(caminho).map_err(|e| Erro::Arquivo(format!("{caminho}: {e}")))?;
    if !caminho.to_ascii_lowercase().ends_with(".dbc") {
        return Ok(bruto);
    }
    if bruto.len() < 12 {
        return Err(Erro::Formato(format!("{caminho}: DBC muito pequeno")));
    }
    let hlen = u16le(&bruto, 8);
    if hlen + 4 > bruto.len() {
        return Err(Erro::Formato(format!("{caminho}: cabeçalho DBC inválido")));
    }
    let nreg = u32::from_le_bytes([bruto[4], bruto[5], bruto[6], bruto[7]]) as usize;
    let previsto = u16le(&bruto, 10).saturating_mul(nreg).saturating_add(hlen + 16);
    let mut saida = Vec::with_capacity(previsto.clamp(1 << 16, 1 << 30));
    saida.extend_from_slice(&bruto[..hlen]);
    blast::descomprimir(&bruto[hlen + 4..], &mut saida).map_err(|m| Erro::Formato(format!("{caminho}: {m}")))?;
    Ok(saida)
}

fn ler_dbf(caminho: &str) -> Result<Dbf, Erro> {
    let buf = carregar(caminho)?;
    if buf.len() < 32 {
        return Err(Erro::Formato(format!("{caminho}: DBF muito pequeno")));
    }
    let nreg = u32::from_le_bytes([buf[4], buf[5], buf[6], buf[7]]) as usize;
    let (hlen, rlen) = (u16le(&buf, 8), u16le(&buf, 10));
    let mut campos = Vec::new();
    let (mut desloc, mut p) = (1usize, 32usize);
    while p + 32 <= hlen && p + 32 <= buf.len() && buf[p] != 0x0D {
        let nome: Vec<u8> = buf[p..p + 11].iter().copied().take_while(|&c| c != 0 && c != b' ').collect();
        let tipo = buf[p + 11];
        let (mut tamanho, mut decimais) = (buf[p + 16] as usize, buf[p + 17]);
        if tipo == b'C' {
            tamanho |= (buf[p + 17] as usize) << 8; // texto longo: o byte dos decimais estende o tamanho
            decimais = 0;
        }
        campos.push(Campo { nome: String::from_utf8_lossy(&nome).into_owned(), tipo, tamanho, decimais, deslocamento: desloc });
        desloc += tamanho;
        p += 32;
    }
    // registros disponíveis podem ser menos que os declarados
    let disponiveis = buf.len().saturating_sub(hlen) / rlen.max(1);
    Ok(Dbf { nreg: nreg.min(disponiveis), buf, hlen, rlen, campos })
}

impl Dbf {
    fn registro(&self, r: usize) -> &[u8] {
        let i = self.hlen + r * self.rlen;
        &self.buf[i..i + self.rlen]
    }

    /// Valor do campo sem espaços e nulos nas pontas.
    fn valor<'a>(&self, reg: &'a [u8], c: &Campo) -> &'a [u8] {
        let ini = c.deslocamento.min(reg.len());
        let fim = (c.deslocamento + c.tamanho).min(reg.len());
        let v = &reg[ini..fim];
        let a = v.iter().position(|&b| b != b' ' && b != 0).unwrap_or(v.len());
        let z = v.iter().rposition(|&b| b != b' ' && b != 0).map_or(a, |i| i + 1);
        &v[a..z]
    }
}

/// Texto escapado para a saída tabulada, convertido da página de código para UTF-8.
fn texto(out: &mut Vec<u8>, v: &[u8], pagina: Option<&[u32; 128]>) {
    for &c in v {
        match c {
            b'\\' => out.extend_from_slice(b"\\\\"),
            b'\t' => out.extend_from_slice(b"\\t"),
            b'\n' => out.extend_from_slice(b"\\n"),
            b'\r' => out.extend_from_slice(b"\\r"),
            0 => {}
            c if c < 0x20 => out.push(b' '),
            c if c < 0x80 => out.push(c),
            c => match pagina {
                None => out.push(c),
                Some(t) => {
                    if let Some(ch) = char::from_u32(t[(c - 0x80) as usize]).filter(|&ch| ch != '\0') {
                        let mut b = [0u8; 4];
                        out.extend_from_slice(ch.encode_utf8(&mut b).as_bytes());
                    }
                }
            },
        }
    }
}

fn digitos(v: &[u8]) -> bool {
    !v.is_empty() && v.iter().all(u8::is_ascii_digit)
}

fn sem_sinal(v: &[u8]) -> &[u8] {
    match v.first() {
        Some(b'-') | Some(b'+') => &v[1..],
        _ => v,
    }
}

fn inteiro(v: &[u8]) -> Option<i64> {
    let d = sem_sinal(v);
    if !digitos(d) || d.len() > 18 {
        return None;
    }
    std::str::from_utf8(v).ok()?.parse::<i64>().ok()
}

fn numerico(v: &[u8]) -> bool {
    let (mut dig, mut ponto) = (0, false);
    for &c in sem_sinal(v) {
        if c.is_ascii_digit() {
            dig += 1;
        } else if c == b'.' && !ponto {
            ponto = true;
        } else {
            return false;
        }
    }
    dig > 0
}

fn data(v: &[u8]) -> bool {
    if v.len() != 8 || !digitos(v) {
        return false;
    }
    let n = |a: usize, b: usize| v[a..b].iter().fold(0i32, |s, &c| s * 10 + (c - b'0') as i32);
    let (a, m, d) = (n(0, 4), n(4, 6), n(6, 8));
    const DIAS: [i32; 12] = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if !(1850..=2100).contains(&a) || !(1..=12).contains(&m) || d < 1 || d > DIAS[m as usize - 1] {
        return false;
    }
    !(m == 2 && d == 29 && !((a % 4 == 0 && a % 100 != 0) || a % 400 == 0))
}

enum Coluna {
    Constante(Vec<u8>),
    Campo { nome: String, indice: Option<usize>, tipo: u8, invalidos: u64, exemplo: Vec<u8> },
}

fn plano(dbf: &Dbf, spec: Option<&str>) -> Vec<Coluna> {
    match spec {
        None => dbf
            .campos
            .iter()
            .enumerate()
            .map(|(i, c)| Coluna::Campo { nome: c.nome.clone(), indice: Some(i), tipo: b't', invalidos: 0, exemplo: vec![] })
            .collect(),
        Some(s) => s
            .split(',')
            .filter(|t| !t.is_empty())
            .map(|t| {
                if let Some(k) = t.strip_prefix('=') {
                    return Coluna::Constante(k.as_bytes().to_vec());
                }
                let (nome, tipo) = match t.split_once(':') {
                    Some((n, ti)) => (n, ti.bytes().next().unwrap_or(b't')),
                    None => (t, b't'),
                };
                let indice = dbf.campos.iter().position(|c| c.nome.eq_ignore_ascii_case(nome));
                Coluna::Campo { nome: nome.to_string(), indice, tipo, invalidos: 0, exemplo: vec![] }
            })
            .collect(),
    }
}

struct Resultado {
    linhas: u64,
    invalidos: BTreeMap<String, (u64, String)>,
    ausentes: Vec<String>,
    nao_mapeados: Vec<String>,
}

fn converter(caminho: &str, destino: &str, spec: Option<&str>, codificacao: &str, cabecalho: bool) -> Result<Resultado, Erro> {
    let pagina = match codificacao.to_ascii_lowercase().as_str() {
        "utf-8" | "utf8" | "ascii" => None,
        c => Some(codepages::tabela(c).ok_or_else(|| Erro::Formato(format!("codificação não suportada: {c}")))?),
    };
    let dbf = ler_dbf(caminho)?;
    let mut cols = plano(&dbf, spec);
    let arq = File::create(destino).map_err(|e| Erro::Arquivo(format!("{destino}: {e}")))?;
    let mut w = BufWriter::with_capacity(1 << 20, arq);
    let mut linha: Vec<u8> = Vec::with_capacity(4096);
    if cabecalho {
        let nomes: Vec<&str> = cols
            .iter()
            .map(|c| match c {
                Coluna::Campo { nome, .. } => nome.as_str(),
                Coluna::Constante(_) => "",
            })
            .collect();
        linha.extend_from_slice(nomes.join("\t").as_bytes());
        linha.push(b'\n');
        w.write_all(&linha).map_err(|e| Erro::Arquivo(format!("{destino}: {e}")))?;
    }
    let mut linhas = 0u64;
    for r in 0..dbf.nreg {
        let reg = dbf.registro(r);
        if reg.first() == Some(&b'*') {
            continue; // registro apagado
        }
        linha.clear();
        for (j, col) in cols.iter_mut().enumerate() {
            if j > 0 {
                linha.push(b'\t');
            }
            let (indice, tipo, invalidos, exemplo) = match col {
                Coluna::Constante(k) => {
                    linha.extend_from_slice(k);
                    continue;
                }
                Coluna::Campo { indice, tipo, invalidos, exemplo, .. } => (indice, *tipo, invalidos, exemplo),
            };
            let Some(i) = *indice else {
                linha.extend_from_slice(b"\\N");
                continue;
            };
            let v = dbf.valor(reg, &dbf.campos[i]);
            if v.is_empty() {
                linha.extend_from_slice(b"\\N");
                continue;
            }
            let ok = match tipo {
                b's' => inteiro(v).is_some_and(|x| (-32768..=32767).contains(&x)),
                b'i' => inteiro(v).is_some_and(|x| (-2147483648..=2147483647).contains(&x)),
                b'b' => inteiro(v).is_some(),
                b'n' => numerico(v),
                b'd' => data(v),
                b'B' => v.len() == 1 && (v[0] == b'0' || v[0] == b'1'),
                _ => true,
            };
            if !ok {
                linha.extend_from_slice(b"\\N");
                if *invalidos == 0 {
                    exemplo.extend_from_slice(&v[..v.len().min(39)]);
                }
                *invalidos += 1;
                continue;
            }
            match tipo {
                b's' | b'i' | b'b' | b'n' => linha.extend_from_slice(v),
                b'd' => {
                    linha.extend_from_slice(&v[..4]);
                    linha.push(b'-');
                    linha.extend_from_slice(&v[4..6]);
                    linha.push(b'-');
                    linha.extend_from_slice(&v[6..8]);
                }
                b'B' => linha.push(if v[0] == b'1' { b't' } else { b'f' }),
                b'z' if v.iter().all(|&c| c == b'0') => linha.extend_from_slice(b"\\N"),
                _ => texto(&mut linha, v, pagina),
            }
        }
        linha.push(b'\n');
        w.write_all(&linha).map_err(|e| Erro::Arquivo(format!("{destino}: {e}")))?;
        linhas += 1;
    }
    w.flush().map_err(|e| Erro::Arquivo(format!("{destino}: {e}")))?;

    let mut res = Resultado { linhas, invalidos: BTreeMap::new(), ausentes: vec![], nao_mapeados: vec![] };
    let mut usados = vec![false; dbf.campos.len()];
    for col in &cols {
        if let Coluna::Campo { nome, indice, invalidos, exemplo, .. } = col {
            match indice {
                Some(i) => usados[*i] = true,
                None => res.ausentes.push(nome.clone()),
            }
            if *invalidos > 0 {
                let mut ex = Vec::new();
                texto(&mut ex, exemplo, pagina);
                res.invalidos.insert(nome.clone(), (*invalidos, String::from_utf8_lossy(&ex).into_owned()));
            }
        }
    }
    res.nao_mapeados = dbf.campos.iter().zip(usados).filter(|(_, u)| !u).map(|(c, _)| c.nome.clone()).collect();
    Ok(res)
}

/// (número de registros, [(nome, tipo, tamanho, decimais)]) de um DBC ou DBF.
#[pyfunction]
fn campos(py: Python<'_>, caminho: String) -> PyResult<(usize, Vec<(String, String, usize, u8)>)> {
    let dbf = py.allow_threads(|| ler_dbf(&caminho))?;
    let lista = dbf
        .campos
        .iter()
        .map(|c| (c.nome.clone(), (c.tipo as char).to_string(), c.tamanho, c.decimais))
        .collect();
    Ok((dbf.nreg, lista))
}

/// Grava em `destino` o texto tabulado (UTF-8) dos registros. Sem `spec`, todos os campos como texto;
/// `cabecalho` = primeira linha com os nomes das colunas.
/// Devolve {"linhas", "invalidos": {campo: (quantidade, exemplo)}, "ausentes": [...], "nao_mapeados": [...]}.
#[pyfunction]
#[pyo3(signature = (caminho, destino, spec=None, codificacao="cp850".to_string(), cabecalho=false))]
fn para_tsv<'py>(
    py: Python<'py>,
    caminho: String,
    destino: String,
    spec: Option<String>,
    codificacao: String,
    cabecalho: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let r = py.allow_threads(|| converter(&caminho, &destino, spec.as_deref(), &codificacao, cabecalho))?;
    let d = PyDict::new(py);
    d.set_item("linhas", r.linhas)?;
    d.set_item("invalidos", r.invalidos)?;
    d.set_item("ausentes", r.ausentes)?;
    d.set_item("nao_mapeados", r.nao_mapeados)?;
    Ok(d)
}

/// Descomprime um DBC para um DBF comum em `destino`.
#[pyfunction]
fn descomprimir(py: Python<'_>, caminho: String, destino: String) -> PyResult<()> {
    py.allow_threads(|| {
        let buf = carregar(&caminho)?;
        fs::write(&destino, buf).map_err(|e| Erro::Arquivo(format!("{destino}: {e}")))
    })?;
    Ok(())
}

#[pymodule]
fn _dbc(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(campos, m)?)?;
    m.add_function(wrap_pyfunction!(para_tsv, m)?)?;
    m.add_function(wrap_pyfunction!(descomprimir, m)?)?;
    Ok(())
}
