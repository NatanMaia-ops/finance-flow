# Funcionários — demonstração C1

A tela Flet usa os adaptadores e serviços da V2. Oferece cadastro, renomeação, situação, histórico,
prévia e confirmação de pagamento e estorno. Não acessa SQL diretamente.

Para abrir uma demonstração com banco novo e dados sintéticos, usando a `.venv` do projeto:

```powershell
.\.venv\Scripts\python.exe -B tests\apoio\demo_tela_funcionarios.py
```

A demonstração cria o banco em um diretório temporário; não abre banco existente. Flet Desktop precisa
do cliente Windows correspondente. Para apontar ao cliente verificado, defina `FLET_VIEW_PATH` **somente
na sessão de demonstração** como a pasta que contém `flet.exe`. Não há configuração global no projeto.
Se o cliente não estiver disponível, Flet pode tentar baixá-lo automaticamente: verifique sua origem e
integridade antes de utilizá-lo.

A tela ainda precisa de revisão independente e validação visual dos fluxos antes de uso com dados reais.
