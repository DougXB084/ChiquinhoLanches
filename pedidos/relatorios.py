"""Consultas do histórico de pedidos e do relatório de vendas (área da cantina).

Regra usada nos relatórios: **ganhos = soma dos pedidos entregues**. Pedidos
cancelados (reembolsados) e pedidos ainda em andamento não entram no ganho,
no mesmo critério do "vendido hoje" do painel. O dia de um pedido é o dia em
que ele foi feito.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.models import ItemPedido, Pedido

CENTAVOS = Decimal("0.01")


def _dinheiro(valor):
    return Decimal(valor or 0).quantize(CENTAVOS, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------- Histórico

def filtrar_historico(filtros):
    """Pedidos (de qualquer situação) que atendem aos filtros já validados."""
    pedidos = Pedido.objects.select_related("usuario__perfil").prefetch_related(
        "itens__produto"
    )

    if filtros.get("dia"):
        pedidos = pedidos.filter(data__date=filtros["dia"])
    if filtros.get("valor_min") is not None:
        pedidos = pedidos.filter(total__gte=filtros["valor_min"])
    if filtros.get("valor_max") is not None:
        pedidos = pedidos.filter(total__lte=filtros["valor_max"])
    if filtros.get("status"):
        pedidos = pedidos.filter(status=filtros["status"])

    # Cada palavra digitada precisa aparecer no nome, usuário ou matrícula.
    for termo in (filtros.get("aluno") or "").split():
        pedidos = pedidos.filter(
            Q(usuario__first_name__icontains=termo)
            | Q(usuario__last_name__icontains=termo)
            | Q(usuario__username__icontains=termo)
            | Q(usuario__perfil__matricula__icontains=termo)
        )
    return pedidos.order_by("-data", "-pk")


def resumir_historico(pedidos):
    """Totais do que está sendo mostrado (todas as páginas)."""
    # Os apelidos não podem se chamar "total": já existe um campo com esse nome.
    soma = pedidos.aggregate(
        n_pedidos=Count("pk"),
        n_entregues=Count("pk", filter=Q(status=Pedido.Status.ENTREGUE)),
        n_cancelados=Count("pk", filter=Q(status=Pedido.Status.CANCELADO)),
        soma_entregues=Sum("total", filter=Q(status=Pedido.Status.ENTREGUE)),
    )
    return {
        "total": soma["n_pedidos"],
        "entregues": soma["n_entregues"],
        "cancelados": soma["n_cancelados"],
        "em_andamento": soma["n_pedidos"] - soma["n_entregues"] - soma["n_cancelados"],
        "valor_entregues": _dinheiro(soma["soma_entregues"]),
    }


# ------------------------------------------------------------- Relatório

@dataclass
class ItemRanking:
    produto_id: int
    nome: str
    quantidade: int
    valor: Decimal
    no_cardapio: bool


@dataclass
class Relatorio:
    inicio: date
    fim: date
    dias_periodo: int
    periodo_limitado_a_hoje: bool
    ganhos_totais: Decimal
    media_por_dia: Decimal
    pedidos_entregues: int
    pedidos_cancelados: int
    pedidos_em_andamento: int
    dias_com_vendas: int
    ranking: list = field(default_factory=list)
    por_dia: list = field(default_factory=list)

    @property
    def itens_mais_pedidos(self):
        """Todos os itens empatados na primeira posição (normalmente um só)."""
        if not self.ranking:
            return []
        topo = self.ranking[0].quantidade
        return [i for i in self.ranking if i.quantidade == topo]

    @property
    def quantidade_item_mais_pedido(self):
        return self.ranking[0].quantidade if self.ranking else 0

    @property
    def nome_item_mais_pedido(self):
        return " e ".join(i.nome for i in self.itens_mais_pedidos)


def gerar_relatorio(inicio, fim, hoje=None):
    """Monta o relatório do período [inicio, fim], datas inclusivas."""
    hoje = hoje or timezone.localdate()
    no_periodo = Pedido.objects.filter(data__date__range=(inicio, fim))
    entregues = no_periodo.filter(status=Pedido.Status.ENTREGUE)

    ganhos = _dinheiro(entregues.aggregate(t=Sum("total"))["t"])

    # A média usa os dias do período, mas nunca conta dias que ainda não chegaram.
    fim_efetivo = min(fim, hoje)
    dias = (fim_efetivo - inicio).days + 1 if fim_efetivo >= inicio else 0
    media = _dinheiro(ganhos / dias) if dias else Decimal("0.00")

    por_dia = [
        {"dia": linha["dia"], "pedidos": linha["pedidos"], "ganhos": _dinheiro(linha["ganhos"])}
        for linha in entregues.annotate(dia=TruncDate("data"))
        .values("dia")
        .annotate(pedidos=Count("pk"), ganhos=Sum("total"))
        .order_by("dia")
    ]

    # O ranking vem dos itens gravados nos pedidos: continua valendo para
    # produtos que depois foram desativados ou saíram do cardápio.
    valor_item = ExpressionWrapper(
        F("quantidade") * F("preco"),
        output_field=DecimalField(max_digits=12, decimal_places=2),
    )
    ranking = [
        ItemRanking(
            produto_id=linha["produto_id"],
            nome=linha["produto__nome"],
            quantidade=linha["quantidade_total"],
            valor=_dinheiro(linha["valor_total"]),
            no_cardapio=linha["produto__ativo"],
        )
        for linha in ItemPedido.objects.filter(pedido__in=entregues)
        .values("produto_id", "produto__nome", "produto__ativo")
        .annotate(quantidade_total=Sum("quantidade"), valor_total=Sum(valor_item))
        .order_by("-quantidade_total", "produto__nome")
    ]

    contagem = no_periodo.aggregate(
        cancelados=Count("pk", filter=Q(status=Pedido.Status.CANCELADO)),
        em_andamento=Count(
            "pk",
            filter=Q(
                status__in=[
                    Pedido.Status.PENDENTE,
                    Pedido.Status.EM_PREPARACAO,
                    Pedido.Status.PRONTO,
                ]
            ),
        ),
    )

    return Relatorio(
        inicio=inicio,
        fim=fim,
        dias_periodo=dias,
        periodo_limitado_a_hoje=fim > hoje,
        ganhos_totais=ganhos,
        media_por_dia=media,
        pedidos_entregues=sum(l["pedidos"] for l in por_dia),
        pedidos_cancelados=contagem["cancelados"],
        pedidos_em_andamento=contagem["em_andamento"],
        dias_com_vendas=len(por_dia),
        ranking=ranking,
        por_dia=por_dia,
    )
