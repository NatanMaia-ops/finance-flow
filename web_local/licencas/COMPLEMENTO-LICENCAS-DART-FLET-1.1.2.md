# Complemento de licenciamento — dependências Dart do cliente Flet 1.1.2

Este documento acompanha o pacote Casa do Leite (a partir da 1.1.0, dentro da pasta `licencas`); foi escrito na entrega da 1.0.0 e a análise vale para o `flet-web` 1.1.2, que o pacote continua fixando.

## Associação com o cliente Web distribuído

O pacote de instalação fixa `flet-web==1.1.2` em `web_local/requirements-web.txt`, com SHA-256 `dd6e771d53ff05cbc16b515ad75c3450a68ec3d0ec0533300c8395429c75762d`. Esse hash coincide com o checksum do wheel `flet_web-1.1.2-py3-none-any.whl` publicado no PyPI. O PyPI identifica esse wheel como cliente Web Flet compilado em Flutter.

O lockfile em `client/pubspec.lock` na tag oficial Flet `v1.1.2` resolve os seis pacotes abaixo, todos do repositório `pub.dev`, com as versões e hashes de arquivo indicados. Isso confirma a associação por versão e pelo lockfile do código-fonte daquela tag. Não é uma prova criptográfica da cadeia de build do wheel: o PyPI registra que os arquivos dessa versão foram publicados sem metadados de proveniência/atestado de build. Portanto, não se afirma que o wheel foi reconstruído a partir desse lockfile específico.

## Pacotes MPL-2.0 e fontes

Os metadados/licenças das páginas de versão no pub.dev indicam MPL-2.0 para cinco pacotes. Para `dbus`, o campo resumido de licença do pub.dev está como “unknown”, mas a página de licença da versão apresenta o texto da Mozilla Public License 2.0. As seis referências estão registradas abaixo; os hashes são os valores SHA-256 do arquivo de pacote registrados no lockfile oficial, não hashes recalculados localmente neste complemento.

| Pacote | Versão | SHA-256 do arquivo pub.dev (lockfile Flet `v1.1.2`) | Arquivo-fonte e licença |
|---|---:|---|---|
| `autotrie` | `2.0.0` | `55da6faefb53cfcb0abb2f2ca8636123fb40e35286bb57440d2cf467568188f8` | [Arquivo](https://pub.dev/api/archives/autotrie-2.0.0.tar.gz) · [versão/licença](https://pub.dev/packages/autotrie/versions/2.0.0) · MPL-2.0 |
| `dbus` | `0.7.15` | `a48d5da28e89bd02196e80d81ed8d7954923d00a0f4a68cc20b575038f023383` | [Arquivo](https://pub.dev/api/archives/dbus-0.7.15.tar.gz) · [versão](https://pub.dev/packages/dbus/versions/0.7.15) · [texto de licença](https://pub.dev/packages/dbus/versions/0.7.15/license) · texto MPL-2.0; campo-resumo do pub.dev consta como desconhecido |
| `geoclue` | `0.1.1` | `c2a998c77474fc57aa00c6baa2928e58f4b267649057a1c76738656e9dbd2a7f` | [Arquivo](https://pub.dev/api/archives/geoclue-0.1.1.tar.gz) · [versão/licença](https://pub.dev/packages/geoclue/versions/0.1.1) · MPL-2.0 |
| `gsettings` | `0.2.8` | `1b0ce661f5436d2db1e51f3c4295a49849f03d304003a7ba177d01e3a858249c` | [Arquivo](https://pub.dev/api/archives/gsettings-0.2.8.tar.gz) · [versão/licença](https://pub.dev/packages/gsettings/versions/0.2.8) · MPL-2.0 |
| `nm` | `0.5.0` | `2c9aae4127bdc8993206464fcc063611e0e36e72018696cd9631023a31b24254` | [Arquivo](https://pub.dev/api/archives/nm-0.5.0.tar.gz) · [versão/licença](https://pub.dev/packages/nm/versions/0.5.0) · MPL-2.0 |
| `upower` | `0.7.0` | `cf042403154751180affa1d15614db7fa50234bc2373cd21c3db666c38543ebf` | [Arquivo](https://pub.dev/api/archives/upower-0.7.0.tar.gz) · [versão/licença](https://pub.dev/packages/upower/versions/0.7.0) · MPL-2.0 |

## Obtenção e conferência das fontes

Entregue este complemento junto com o ZIP, mantendo-o identificável como material de licenciamento do Casa do Leite 1.0.0. Para obter uma fonte, abra o link “Arquivo” da tabela e salve o `.tar.gz`. No Windows PowerShell, confira o SHA-256 do arquivo baixado:

```powershell
Get-FileHash .\autotrie-2.0.0.tar.gz -Algorithm SHA256
```

Compare o resultado com a linha correspondente. Substitua o nome do arquivo para cada pacote. O conteúdo-fonte e seu arquivo de licença permanecem no arquivo publicado no pub.dev; os links de versão acima também expõem a licença identificada para aquela versão. Se algum endereço público deixar de funcionar, forneça ao destinatário o arquivo-fonte correspondente obtido do pub.dev ou solicite nova cópia ao responsável indicado no aviso de licenças que acompanha o ZIP.

## Escopo e ressalvas

- As seis versões são entradas transitivas do lockfile do cliente Flet v1.1.2. As páginas de `geoclue`, `gsettings`, `nm` e `upower` declaram plataforma Linux; `dbus` descreve acesso a serviços D-Bus/Linux. Isso dá contexto às dependências, mas não é usado aqui como prova de que código delas foi ou não incorporado ao JavaScript final.
- O lockfile fornece os hashes esperados dos arquivos de pacote. Eles devem ser recalculados a partir dos arquivos obtidos antes de registrar uma conferência local; este documento não afirma que o conteúdo dos seis arquivos foi baixado e re-hashado durante sua preparação.
- A MPL-2.0 requer disponibilizar o código-fonte coberto e informar meios razoáveis para obtê-lo. Este complemento fornece versão, URL direta do arquivo e checksum esperado, e deve acompanhar a entrega. Essa avaliação operacional não é parecer jurídico.

## Referências de origem

- [Lockfile do cliente Flet na tag `v1.1.2`](https://github.com/flet-dev/flet/blob/v1.1.2/client/pubspec.lock)
- [Pubspec do cliente na tag `v1.1.2`](https://github.com/flet-dev/flet/blob/v1.1.2/client/pubspec.yaml)
- [Release PyPI `flet-web` 1.1.2](https://pypi.org/project/flet-web/1.1.2/)
- [Mozilla Public License 2.0](https://www.mozilla.org/MPL/2.0/)
