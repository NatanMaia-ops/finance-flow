# Inventário dos pacotes Python da versão Web local (M5.1-E)

Fonte: os pacotes efetivamente instalados no ambiente Web de referência (M5-1C, Python 3.14.7, Windows x64) e os wheels oficiais do PyPI com os SHA-256 de `web_local/requirements-web.txt`. "Texto conferido" = o arquivo de licença do pacote foi lido por busca das frases características da licença declarada (MIT, BSD-3-Clause, Apache-2.0, MPL-2.0, PSF-2.0); não é parecer jurídico. "Carregado" = o módulo apareceu em `sys.modules` numa sessão real (a PoC, M5.1-D); os demais são dependências declaradas do Flet ou do uvicorn e ficam instalados.

| Pacote | Versão | Licença declarada | Texto conferido | Carregado na sessão | Pasta | SHA-256 do wheel |
|---|---|---|---|---|---|---|
| annotated-doc | 0.0.7 | MIT | MIT | sim | `pacotes/annotated-doc-0.0.7/` | `6bc31bbbec6dfaaedc1676dbc11dbda96fe22a2b5c400e9ebad113fec44a9dc6` |
| annotated-types | 0.8.0 | MIT | MIT | sim | `pacotes/annotated-types-0.8.0/` | `f072f4d804ea359e4eaf198b1af7a8b0943881a87f31bb764f8bf219bb9419e0` |
| anyio | 4.16.0 | MIT | MIT | sim | `pacotes/anyio-4.16.0/` | `c66ae634e0b8228396b801741beb3294326d4b6102f7bba4041c0dfb58c29026` |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) | aviso MPL-2.0 no LICENSE do pacote + texto integral da MPL-2.0 (mozilla.org), ver `mpl-2.0/FONTES-MPL.md` | não | `pacotes/certifi-2026.11.20/` | `7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f` |
| click | 8.5.1 | BSD-3-Clause | BSD-3-Clause | sim | `pacotes/click-8.5.1/` | `8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37` |
| fastapi | 0.165.0 | MIT | MIT | sim | `pacotes/fastapi-0.165.0/` | `896f48462042bb4f162147eb8fac7e858753dc1f486765709baf105d70e4fc5b` |
| flet | 1.1.2 | Apache-2.0 | Apache-2.0 (arquivo ausente do wheel; texto do repositório flet-dev/flet, tag v1.1.2) | sim | `pacotes/flet-1.1.2/` | `56a29f7d4103cff9da7925e967bac367318dfb69f91db2258befa9ddab0552ff` |
| flet-web | 1.1.2 | Apache-2.0 | NOTICES do flet-web, verbatim (MIT, BSD, Apache-2.0, MPL-2.0 e outras) | sim | `pacotes/flet-web-1.1.2/` | `dd6e771d53ff05cbc16b515ad75c3450a68ec3d0ec0533300c8395429c75762d` |
| h11 | 0.16.0 | MIT License | MIT | não | `pacotes/h11-0.16.0/` | `63cf8bbe7522de3bf65932fda1d9c2772064ffb3dae62d55932da54b31cb6c86` |
| httpcore | 1.0.9 | BSD-3-Clause | BSD-3-Clause | não | `pacotes/httpcore-1.0.9/` | `2d400746a40668fc9dec9810239072b40b4484b640a8c38fd654a024c7a1bf55` |
| httptools | 0.9.0 | MIT | MIT | sim | `pacotes/httptools-0.9.0/` | `edd5aa045fa3cc57143db018dd32ce7962bd5b525d05230709015d7e570100aa` |
| httpx | 0.29.0 | BSD-3-Clause | BSD-3-Clause | não | `pacotes/httpx-0.29.0/` | `6734dcf742ced6e8018e45d3f9f7728975b6b3e1085a24f3e2c056069d858bd1` |
| idna | 3.20 | BSD-3-Clause | BSD-3-Clause | não | `pacotes/idna-3.20/` | `ab7ae7122974553370f0bdb919e1a960b2cd1bc1ef0276416d896db81c14582c` |
| msgpack | 1.2.4 | Apache-2.0 | Apache-2.0 | sim | `pacotes/msgpack-1.2.4/` | `80f5d4fda1ba373d95933f98e6c1d18247feffac839fda3930bdd85e6561bb5f` |
| oauthlib | 4.0.1 | BSD-3-Clause (arquivo LICENSE; metadados sem campo) | BSD-3-Clause | não | `pacotes/oauthlib-4.0.1/` | `498a298876e996301950a5b053d12c31628bb7b895db03666430c69ce182eb61` |
| opentelemetry-api | 1.45.3 | Apache-2.0 | Apache-2.0 | sim | `pacotes/opentelemetry-api-1.45.3/` | `7b9fcabfdfda5167446caa86641f085915fc1eb7ea9cbd23038c861f6a3c02bf` |
| pydantic | 2.14.4 | MIT | MIT | sim | `pacotes/pydantic-2.14.4/` | `653a2ad9f6d8858529c77c72717d0ea991d6c6837fe683246b2f4b2bbfc3fadc` |
| pydantic_core | 2.50.5 | MIT | MIT | sim | `pacotes/pydantic_core-2.50.5/` | `887424ba7c2145e97f131bc2cc73383a8c464d7bcd56eb98bbd941afb6868b95` |
| python-dotenv | 1.2.4 | BSD-3-Clause (arquivo LICENSE; metadados sem campo) | BSD-3-Clause | não | `pacotes/python-dotenv-1.2.4/` | `42269a8a5b3fd54ffa6f3d84b18abed50064717576b4ecf03dc4a55d8aa04fdc` |
| PyYAML | 6.0.4 | MIT License | MIT | não | `pacotes/PyYAML-6.0.4/` | `1d2f08c122727c86f8303bb1dd45159ca1de1f2d68798e671ec46974e321008e` |
| repath | 0.9.0 | MIT License | MIT | não | `pacotes/repath-0.9.0/` | `ee079d6c91faeb843274d22d8f786094ee01316ecfe293a1eb6546312bb6a318` |
| six | 1.17.0 | MIT License | MIT | não | `pacotes/six-1.17.0/` | `4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274` |
| starlette | 1.10.0 | BSD-3-Clause | BSD-3-Clause | sim | `pacotes/starlette-1.10.0/` | `478c0ab3b4ced6e82719849c118fa406f0278a3499c1a898cd15cd31bdc38ce4` |
| typing-inspection | 0.4.5 | MIT | MIT | sim | `pacotes/typing-inspection-0.4.5/` | `bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39` |
| typing_extensions | 4.16.0 | PSF-2.0 | PSF-2.0 | sim | `pacotes/typing_extensions-4.16.0/` | `481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8` |
| uvicorn | 0.55.0 | BSD-3-Clause | BSD-3-Clause | sim | `pacotes/uvicorn-0.55.0/` | `bee604c5af6e15fb0584913c632b222c09db1048c26fc05053203207c4b9e37d` |
| watchfiles | 1.3.0 | MIT License | MIT | sim | `pacotes/watchfiles-1.3.0/` | `1acabde19b67e673274e89a04d613b7fb1f122e2c4b8ec9a581e59c149264b61` |
| websockets | 17.4 | BSD-3-Clause | BSD-3-Clause | sim | `pacotes/websockets-17.4/` | `70293c25d79d1f084fdd665894481547575e429d2a75e8d72caec2f6b6b07af8` |

`pip` está no ambiente virtual mas não é componente do produto. Wheels com código nativo: httptools, msgpack, pydantic_core, PyYAML, watchfiles, websockets (todos `cp314 win_amd64`, exceto watchfiles, `abi3`).
