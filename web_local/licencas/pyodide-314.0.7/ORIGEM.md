# Pyodide preservado no flet-web (decisão M5.1-E: preservar; M5.1-F: correspondência verificada)

`flet_web\web\pyodide\` (Pyodide 314.0.7, MPL-2.0) é mantido como vem no wheel `flet-web==1.1.2`. Serve ao modo "Python no navegador" do Flet; o Casa do Leite roda o Python no servidor e não o usa. Nada foi removido nem alterado por nós.

## Correspondência com a versão oficial (verificada em 02/12/2026)
Referências oficiais: release https://github.com/pyodide/pyodide/releases/tag/314.0.7 (arquivo `pyodide-core-314.0.7.tar.bz2`, 6.757.104 bytes, SHA-256 `2abdcc2e35208af406e07724cffa85bc582ced97e9028383ecf5462541393f95`), repositório na tag https://github.com/pyodide/pyodide/tree/314.0.7 e a CDN https://cdn.jsdelivr.net/pyodide/v314.0.7/full/ . Cada arquivo da pasta foi comparado por SHA-256 (SHA-256 completos em `COMPARACAO.sha256.txt`, nesta pasta):

| Arquivo distribuído | Resultado |
|---|---|
| `pyodide.asm.wasm` (`cc36e3ca…`), `pyodide.asm.mjs`, `pyodide.js`, `pyodide.mjs`, `python_cli_entry.mjs`, `pyodide-lock.json`, `package.json` | **idênticos** ao tar oficial do core e ao da CDN |
| `ffi.d.ts`, `pyodide.d.ts`, `python`, `python.bat`, `python.exe` (`ff250e09…`) | **idênticos** ao tar oficial do core (a CDN não serve estes arquivos) |
| `micropip-0.11.1-py3-none-any.whl`, `packaging-26.1-py3-none-any.whl` | **idênticos** aos da CDN |
| `python_stdlib.zip` (`744e1f77…`) | **diferente do oficial** (`fa1957e5…`): mesmos 614 nomes de entrada e 559 módulos, mas os `.py` do oficial vieram compilados como `.pyc` (modificação de empacotamento feita pelo flet-web, não por nós); as 55 entradas que não são módulos Python têm conteúdo idêntico |

Conclusão: a parte MPL-2.0 do Pyodide (o runtime `.wasm`/`.mjs`/`.js`) é a oficial, sem modificação; a fonte correspondente é a tag 314.0.7. A biblioteca padrão do CPython veio em bytecode; sua fonte é o `python_stdlib.zip` oficial acima (o mesmo conteúdo em `.py`) e o CPython 3.14.2 (`"python": "3.14.2"` no `pyodide-lock.json`), tag https://github.com/python/cpython/tree/v3.14.2 .

## Licenças e avisos nesta pasta
- `LICENSE`: MPL-2.0, do repositório do Pyodide na tag 314.0.7.
- `micropip-LICENSE`: MPL-2.0 (micropip 0.11.1, extraída do wheel). `packaging-LICENSE`, `-LICENSE.APACHE`, `-LICENSE.BSD`: packaging 26.1, "Apache-2.0 OR BSD-2-Clause" (extraídas do wheel).
- `CPython-3.14.2-LICENSE`: licença do CPython (PSF) na tag v3.14.2. `CPython-3.14.2-Doc-license.rst`: seção "Licenses and Acknowledgements for Incorporated Software" do CPython 3.14.2, que reproduz os textos de expat, libffi, zlib e libmpdec.
- Bibliotecas identificadas por texto dentro de `pyodide.asm.wasm` (busca por cadeias, **não exaustiva**): zlib 1.3.1 ("deflate/inflate 1.3.1 Copyright 1995-2024 Jean-loup Gailly e Mark Adler"), expat 2.7.3 (`expat_2.7.3`), mpdecimal (`mpdecimal.c`), liblzma/XZ e o próprio CPython (avisos de copyright da PSF, CWI, CNRI e Secret Labs). Os textos cobertos estão em `CPython-3.14.2-Doc-license.rst`. Não foi encontrada cadeia que identifique o runtime do Emscripten (usado para compilar) nem OpenSSL, SQLite ou libffi dentro deste `.wasm`; não afirmo que não existam.
- `python.exe` (1.433.600 bytes, PE x64, importa só `kernel32.dll`, sem assinatura Authenticode): é o arquivo oficial do tar do core do Pyodide (hash idêntico). O servidor Web não o usa e **não foi executado**. Antivírus de terceiros podem sinalizá-lo por ser executável sem assinatura. Remover `pyodide\` não foi testado e **não é recomendado** nesta etapa (não se sabe se algum recurso do cliente Web o referencia).
