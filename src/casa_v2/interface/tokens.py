"""Tokens de dimensão e tipografia do Design System Rural Premium v1 (M4.2-D1). Só valores; nenhuma regra. Sem Flet (``interface/`` é puro); os pesos de fonte ficam em ``componentes.py``.

Alturas de botão e de campo são REFERÊNCIAS de projeto: não viram altura fixa nos controles, para que textos longos, mensagens de
erro e fontes ampliadas nunca sejam cortados.
"""
# Espaçamento
ESPACO_XS, ESPACO_S, ESPACO_M, ESPACO_L, ESPACO_XL, ESPACO_XXL = 4, 8, 12, 16, 24, 32
# Raios
RAIO_CONTROLE = 8
RAIO_CARTAO = 12
# Referências de altura (não aplicadas como altura fixa)
ALTURA_BOTAO_REFERENCIA = 44
ALTURA_CAMPO_REFERENCIA = 48
# Navegação e conteúdo
ICONE_NAVEGACAO = 20
LARGURA_MENU = 240                     # referência de projeto: 232; 240 acomoda "Movimentações (atual)" em negrito em uma linha
RESPIRO_MENU = ESPACO_L
PADDING_CONTEUDO = ESPACO_XL
PADDING_CONTEUDO_COMPACTO = 14         # faixa compacta (inalterado desde a M3)
CONTEUDO_MAXIMO = 1200
PADDING_PAINEL = ESPACO_L
PADDING_CARTAO_INTERNO = 14            # cartões internos já existentes (inalterado)

# Tipografia: tamanho e peso. A fonte é a do Flet/Windows (Segoe UI), ver FONTE_FAMILIA.
FONTE_FAMILIA = "Segoe UI"
TAM_SALDO_CONSOLIDADO = 36
TAM_TITULO_PAGINA = 28
TAM_SALDO_INDIVIDUAL = 28
TAM_TITULO_SECAO = 20
TAM_TITULO_COMPONENTE = 16
TAM_TEXTO = 14
TAM_AUXILIAR = 12
