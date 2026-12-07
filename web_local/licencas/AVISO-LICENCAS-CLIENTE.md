# Aviso de licenças: Casa do Leite Financeiro (versão Web local)

## Licença do Casa do Leite (código próprio)

O Casa do Leite Financeiro, versão 1.1.0, é software **proprietário**. Copyright © 2026 Natan Alencar Maia. Todos os direitos reservados. O código próprio (pastas `src\casa_v2` e `web_local`, salvo o que esta pasta indicar como de terceiros) é licenciado ao cliente para uso interno, de forma perpétua, não exclusiva e intransferível, nos termos do arquivo `LICENSE` (na raiz do pacote) e do contrato celebrado com o cliente. A titularidade e as demais condições ficam confirmadas apenas pelo contrato. O software não tem chave de ativação, validação remota nem telemetria. Este aviso não substitui o `LICENSE` nem o contrato.

## Componentes de terceiros

O Casa do Leite Financeiro usa componentes de código aberto de terceiros. Eles **continuam sob as licenças de seus autores**, não foram relicenciados e **não ficam sujeitos à licença proprietária acima**; o licenciamento do Casa do Leite não restringe os direitos que essas licenças dão ao cliente sobre os próprios componentes. Esta pasta (`licencas\`) traz os textos e indica onde obter o código-fonte de cada um. As licenças listadas permitem uso comercial e não exigem pagamento aos autores para esta distribuição. Nada aqui é parecer jurídico.

## O que está incluído e sob que licença
| Componente | Licença | Onde estão o texto e a origem |
|---|---|---|
| 28 pacotes Python (flet, flet-web, fastapi, starlette, uvicorn, pydantic, anyio, websockets, httpx e dependências) | MIT, BSD-3-Clause, Apache-2.0 e PSF-2.0 (permissivas); **MPL-2.0** só no certifi | `INVENTARIO.md` (versão, licença e SHA-256 de cada pacote) e `pacotes\<nome>-<versão>\` |
| Cliente Web do Flet (Flutter, Skia/CanvasKit, fontes e pacotes Dart) | MIT, BSD, Apache-2.0, MPL-2.0, Zlib, Unicode e outras, todas listadas | `pacotes\flet-web-1.1.2\NOTICES` (cópia integral do arquivo que acompanha o cliente) |
| hls.js 1.4.10 (player de vídeo do media_kit, não usado pelo sistema) | Apache-2.0; embute eventemitter3 (MIT) e url-toolkit (Apache-2.0) | `hls.js-1.4.10\` (`ORIGEM.md` explica a correspondência com a versão oficial) |
| Pyodide 314.0.7 (Python no navegador; presente no cliente, não usado pelo sistema) | **MPL-2.0**; contém CPython (PSF), zlib, expat, mpdecimal e outros | `pyodide-314.0.7\` (`ORIGEM.md` e `COMPARACAO.sha256.txt`) |
| certifi 2026.11.20 (certificados raiz da Mozilla) | **MPL-2.0** | `pacotes\certifi-2026.11.20\` e `mpl-2.0\FONTES-MPL.md` |

**Não há** libmpv, FFmpeg nem componente LGPL, GPL ou AGPL na instalação Web (o `flet-desktop`, que traria a libmpv, não é instalado).

## Componentes MPL-2.0: como obter o código-fonte correspondente
A MPL-2.0 exige informar onde obter o código-fonte dos arquivos cobertos, que aqui **não foram modificados**. O texto da licença está em `mpl-2.0\MPL-2.0.txt`.

- **certifi 2026.11.20**: o `cacert.pem` (texto) é o próprio código-fonte. Pacote-fonte: https://files.pythonhosted.org/packages/51/33/4cd27639502f010084bcef7a2036391dd637439901341ce1a530f36f6e51/certifi-2026.11.20.tar.gz (SHA-256 `af1cb240a8133f105aa52684a3a3258339d7f2fd0bd4e2812698ff5cf5588c4e`); repositório https://github.com/certifi/python-certifi (tag 2026.11.20). O `cacert.pem` instalado tem SHA-256 `bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1`, igual ao do pacote-fonte.
- **Pyodide 314.0.7**: https://github.com/pyodide/pyodide (tag 314.0.7); release https://github.com/pyodide/pyodide/releases/tag/314.0.7. Os arquivos do runtime são idênticos, por SHA-256, aos oficiais (tabela em `pyodide-314.0.7\COMPARACAO.sha256.txt`).
- **micropip 0.11.1** (dentro do Pyodide): https://github.com/pyodide/micropip ; é Python puro e o wheel é idêntico ao oficial.
- **Pacotes Dart citados no NOTICES sob MPL-2.0** (autotrie, dbus, geoclue, gsettings, nm, upower): https://pub.dev/packages/<nome>, na versão usada pelo Flet 1.1.2. São componentes de Linux e seus nomes não aparecem no código Web distribuído; a fonte fica indicada por precaução.

## Como conferir por conta própria
Sem PowerShell: `python -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" ARQUIVO`, e compare com o SHA-256 indicado nos documentos desta pasta. Os pacotes Python instalados têm hash fixado em `web_local\requirements-web.txt` e são conferidos pelo `pip --require-hashes` na instalação.

## Contato para pedido do código-fonte
O fornecedor responsável pelo Casa do Leite é **Natan Alencar Maia**. Contato para pedidos de indicação das fontes e atendimento: [natanmaia2005@gmail.com](mailto:natanmaia2005@gmail.com). Software: Casa do Leite, versão 1.1.0.

As fontes correspondentes dos componentes MPL-2.0 estão identificadas nos endereços públicos acima e em `mpl-2.0\FONTES-MPL.md`. Este aviso não é uma declaração de aprovação jurídica nem uma oferta adicional de prazo para fornecimento de fontes.
