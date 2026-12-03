# Licenças de terceiros da versão Web local do Casa do Leite

**Comece por `AVISO-LICENCAS-CLIENTE.md`** (texto para o cliente, com as fontes). Os arquivos abaixo são o material técnico de apoio.

Esta pasta acompanha a aplicação. Conteúdo:

- `INVENTARIO.md`: cada pacote Python instalado, versão, licença declarada, verificação do texto, SHA-256 do wheel e pasta do texto.
- `pacotes\<nome>-<versão>\`: os arquivos de licença que o próprio pacote traz (para o `flet`, que não traz, o texto do repositório oficial na tag da versão; para o `flet-web`, o `NOTICES` completo do cliente Web).
- `mpl-2.0\`: texto da MPL-2.0 e `FONTES-MPL.md`, com a indicação verificável das fontes dos componentes sob MPL-2.0 (certifi, Pyodide, micropip, pacotes Dart citados no NOTICES).
- `hls.js-1.4.10\`: licença e origem do hls.js efetivamente distribuído (versão 1.4.10), a correspondência com a versão oficial e as duas bibliotecas embutidas.
- `pyodide-314.0.7\`: licenças, origem e comparação por SHA-256 do Pyodide com a release oficial, preservado como vem no flet-web; inclui o texto do CPython (PSF) e a seção de licenças dos componentes incorporados.

Não há libmpv, FFmpeg nem outro componente LGPL ou GPL no ambiente Web: a busca por `libmpv` no `flet` e no `flet_web` não encontrou nada, o `flet-desktop` não é instalado e nenhum cabeçalho de LGPL, GPL ou AGPL aparece no `NOTICES` além do texto da MPL-2.0 que as cita.

Isto é um inventário técnico das licenças, não parecer jurídico. A oferta de fonte e o texto final para o cliente são decisão do responsável.
