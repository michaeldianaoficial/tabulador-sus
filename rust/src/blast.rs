// SPDX-License-Identifier: AGPL-3.0-or-later
//! Descompressão PKWare DCL "implode" (algoritmo "blast", mesma lógica do blast.c de Mark Adler,
//! distribuído com o zlib), usada nos registros dos arquivos DBC do DATASUS.

use std::sync::OnceLock;

const MAXBITS: usize = 13;

struct Huffman {
    contagem: [i16; MAXBITS + 1],
    simbolo: [i16; 256],
}

/// Monta a tabela de Huffman a partir da representação compacta (comprimentos em sequências).
fn construir(rep: &[u8]) -> Huffman {
    let mut comprimento = [0i16; 256];
    let mut n = 0usize;
    for &b in rep {
        let repeticoes = (b >> 4) as usize + 1;
        for _ in 0..repeticoes {
            if n < comprimento.len() {
                comprimento[n] = (b & 15) as i16;
                n += 1;
            }
        }
    }
    let mut h = Huffman { contagem: [0; MAXBITS + 1], simbolo: [0; 256] };
    for &c in &comprimento[..n] {
        h.contagem[c as usize] += 1;
    }
    let mut desloc = [0i16; MAXBITS + 1];
    for c in 1..MAXBITS {
        desloc[c + 1] = desloc[c] + h.contagem[c];
    }
    for (s, &c) in comprimento[..n].iter().enumerate() {
        if c != 0 {
            h.simbolo[desloc[c as usize] as usize] = s as i16;
            desloc[c as usize] += 1;
        }
    }
    h
}

fn tabelas() -> &'static (Huffman, Huffman, Huffman) {
    static T: OnceLock<(Huffman, Huffman, Huffman)> = OnceLock::new();
    T.get_or_init(|| {
        const LITERAIS: [u8; 98] = [
            11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8, 9, 7, 6, 7, 8, 7, 6, 55, 8, 23,
            24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5, 7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9,
            12, 8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27, 44, 253, 253, 253, 252, 252,
            252, 13, 12, 45, 12, 45, 12, 61, 12, 45, 44, 173,
        ];
        const COMPRIMENTOS: [u8; 6] = [2, 35, 36, 53, 38, 23];
        const DISTANCIAS: [u8; 7] = [2, 20, 53, 230, 247, 151, 248];
        (construir(&LITERAIS), construir(&COMPRIMENTOS), construir(&DISTANCIAS))
    })
}

struct Leitor<'a> {
    entrada: &'a [u8],
    pos: usize,
    buffer: u32,
    nbits: u32,
}

impl Leitor<'_> {
    fn bits(&mut self, n: u32) -> Result<u32, String> {
        let mut v = self.buffer;
        while self.nbits < n {
            let b = *self.entrada.get(self.pos).ok_or("fim inesperado do fluxo comprimido")?;
            v |= (b as u32) << self.nbits;
            self.pos += 1;
            self.nbits += 8;
        }
        self.buffer = v >> n;
        self.nbits -= n;
        Ok(v & ((1u32 << n) - 1))
    }

    fn decodificar(&mut self, h: &Huffman) -> Result<usize, String> {
        let (mut codigo, mut primeiro, mut indice) = (0i32, 0i32, 0i32);
        for c in 1..=MAXBITS {
            codigo |= (self.bits(1)? ^ 1) as i32; // os códigos são gravados invertidos
            let n = h.contagem[c] as i32;
            if codigo < primeiro + n {
                return Ok(h.simbolo[(indice + codigo - primeiro) as usize] as usize);
            }
            indice += n;
            primeiro = (primeiro + n) << 1;
            codigo <<= 1;
        }
        Err("código de Huffman inválido".into())
    }
}

/// Descomprime `entrada` acrescentando os bytes em `saida` (que já pode conter o cabeçalho do DBF).
pub fn descomprimir(entrada: &[u8], saida: &mut Vec<u8>) -> Result<(), String> {
    const BASE: [usize; 16] = [3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264];
    const EXTRA: [u32; 16] = [0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8];
    let (literais, comprimentos, distancias) = tabelas();
    let mut l = Leitor { entrada, pos: 0, buffer: 0, nbits: 0 };
    let codificado = l.bits(8)?;
    if codificado > 1 {
        return Err("cabeçalho implode inválido (literais)".into());
    }
    let dicionario = l.bits(8)?;
    if !(4..=6).contains(&dicionario) {
        return Err("cabeçalho implode inválido (dicionário)".into());
    }
    loop {
        if l.bits(1)? != 0 {
            let s = l.decodificar(comprimentos)?;
            let n = BASE[s] + l.bits(EXTRA[s])? as usize;
            if n == 519 {
                break; // fim do fluxo
            }
            let sbits = if n == 2 { 2 } else { dicionario };
            let dist = (l.decodificar(distancias)? << sbits) + l.bits(sbits)? as usize + 1;
            if dist > saida.len() {
                return Err("distância inválida no fluxo comprimido".into());
            }
            let inicio = saida.len() - dist;
            saida.reserve(n);
            for k in 0..n {
                let b = saida[inicio + k]; // a cópia pode se sobrepor ao que acabou de ser escrito
                saida.push(b);
            }
        } else {
            let b = if codificado != 0 { l.decodificar(literais)? as u8 } else { l.bits(8)? as u8 };
            saida.push(b);
        }
    }
    Ok(())
}
