"""Paleta visual compartilhada da interface Casa do Leite (Design System Rural Premium v1).

Única fonte de cores: nenhuma tela usa HEX direto. As onze primeiras são a paleta aprovada desde o C1; as demais entraram na
M4.2-D1 (``docs/DESIGN_SYSTEM.md``). Os pares de texto e fundo estão cobertos por ``tests/test_contraste_tema.py``.
"""
MARROM = "#563A2C"
FUNDO = "#F5F0EA"
DOURADO = "#D5BC8A"
BRANCO = "#FFFFFF"
SECUNDARIO = "#51463F"
SUPERFICIE = "#FFFDFB"
BORDA = "#E7DDD2"
HOVER = "#EFE6DC"
TEXTO = "#352820"
SUCESSO = "#376B48"
ALERTA = "#A33F37"

# Semânticas da D1: atenção (âmbar escuro) e as superfícies suaves de sucesso, atenção e erro. Texto sobre elas: TEXTO
# (mais de 11:1) ou a própria cor semântica (mais de 5:1).
ATENCAO = "#80591E"
SUPERFICIE_SUCESSO = "#E7F0E9"
SUPERFICIE_ALERTA = "#F9ECE9"
SUPERFICIE_ATENCAO = "#F5E9CF"

# BORDA é só decorativa (divisões, cartões: 1,34:1 sobre branco, de propósito). A borda ESSENCIAL de um campo ou controle precisa de
# 3:1 (WCAG 1.4.11): BORDA_CONTROLE, acrescentada na D1 (4,06:1 sobre branco, 3,58:1 sobre o fundo).
BORDA_CONTROLE = "#8C7B6E"
