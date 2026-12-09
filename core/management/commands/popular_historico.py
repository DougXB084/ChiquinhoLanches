"""Cria um histórico de pedidos de exemplo para testar o histórico e os relatórios.

Uso:
    python manage.py popular_historico
    python manage.py popular_historico --dias 60 --por-dia 15
    python manage.py popular_historico --limpar      # apaga os dados de exemplo e recria

O que é criado:
  - 8 alunos de exemplo (matrículas DEMO001 a DEMO008) e 1 funcionário (DEMO_CANTINA),
    todos com a senha "demo12345";
  - pedidos espalhados pelos últimos dias (por padrão, só dias úteis), com itens,
    preços da época, linha do tempo de status e cancelamentos (pela cantina, com
    justificativa e reembolso, e pelo próprio aluno);
  - 3 pedidos de hoje em andamento (pendente, em preparação e pronto), para o painel;
  - um produto desativado ("Torta de limão") vendido só em dias mais antigos, para
    testar o item "fora do cardápio" no ranking.

Só mexe nos dados de exemplo (usuários que começam com "DEMO"); o estoque dos
produtos não é alterado, porque são pedidos "do passado". Se o cardápio estiver
vazio, o popular_cardapio é executado antes.
"""

import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import (
    Categoria,
    HistoricoStatus,
    ItemPedido,
    Pedido,
    PerfilUsuario,
    Produto,
)

User = get_user_model()

PREFIXO = "DEMO"
SENHA = "demo12345"
FUNCIONARIO = ("DEMO_CANTINA", "Cantina", "Demonstração")
ALUNOS = [
    ("DEMO001", "Ana", "Souza"),
    ("DEMO002", "Bruno", "Lima"),
    ("DEMO003", "Carla", "Mendes"),
    ("DEMO004", "Davi", "Oliveira"),
    ("DEMO005", "Eduarda", "Santos"),
    ("DEMO006", "Felipe", "Costa"),
    ("DEMO007", "Gabriela", "Ribeiro"),
    ("DEMO008", "Heitor", "Alves"),
]
# Pesos: uns alunos pedem bem mais que outros.
PESOS_ALUNOS = [10, 8, 6, 5, 4, 3, 2, 1]

PRODUTO_DESATIVADO = "Torta de limão"
DIAS_SEM_PRODUTO_DESATIVADO = 14  # só aparece em pedidos mais antigos que isso

OBSERVACOES = [
    "Sem cebola.",
    "Cortar ao meio.",
    "Pouco molho, por favor.",
    "Sem gelo.",
    "Bem passado.",
    "Embalar para viagem.",
]
JUSTIFICATIVAS = [
    "Produto acabou durante o preparo.",
    "Chapa em manutenção, não foi possível preparar.",
    "Pedido duplicado, cancelado a pedido do aluno.",
    "Aluno não retirou o pedido a tempo.",
]


class Command(BaseCommand):
    help = "Cria usuários, pedidos e histórico de status de exemplo para testar os relatórios."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dias", type=int, default=30,
            help="Quantos dias para trás (contando hoje). Padrão: 30.",
        )
        parser.add_argument(
            "--por-dia", type=int, default=10, dest="por_dia",
            help="Média de pedidos por dia com vendas. Padrão: 10.",
        )
        parser.add_argument(
            "--fins-de-semana", action="store_true", dest="fins_de_semana",
            help="Também cria pedidos em sábados e domingos.",
        )
        parser.add_argument(
            "--limpar", action="store_true",
            help="Apaga os dados de exemplo anteriores antes de criar.",
        )
        parser.add_argument(
            "--seed", type=int, default=42,
            help="Semente do sorteio (mesma semente = mesmos dados). Padrão: 42.",
        )

    def handle(self, *args, **opcoes):
        if opcoes["dias"] < 1 or opcoes["por_dia"] < 1:
            raise CommandError("--dias e --por-dia precisam ser maiores que zero.")

        if opcoes["limpar"]:
            self._limpar()
        elif Pedido.objects.filter(usuario__username__startswith=PREFIXO).exists():
            self.stdout.write(self.style.WARNING(
                "Já existe histórico de exemplo. Use --limpar para apagar e recriar."
            ))
            return

        if not Produto.objects.filter(ativo=True).exists():
            self.stdout.write("Cardápio vazio: executando popular_cardapio primeiro...")
            call_command("popular_cardapio", stdout=self.stdout)

        rng = random.Random(opcoes["seed"])
        with transaction.atomic():
            alunos = [self._usuario(u, n, s, PerfilUsuario.Tipo.ALUNO) for u, n, s in ALUNOS]
            cantina = self._usuario(*FUNCIONARIO, PerfilUsuario.Tipo.FUNCIONARIO)
            ativos, desativado = self._produtos(rng)
            criados = self._criar_pedidos(rng, opcoes, alunos, cantina, ativos, desativado)

        self._resumo(criados)

    # ------------------------------------------------------------ preparação

    def _limpar(self):
        antigos = Pedido.objects.filter(usuario__username__startswith=PREFIXO)
        pedidos = antigos.count()
        antigos.delete()
        # Itens de pedido protegem o produto; depois de apagar os pedidos ele pode sair.
        Produto.objects.filter(
            nome=PRODUTO_DESATIVADO, ativo=False, itens_pedido__isnull=True
        ).delete()
        User.objects.filter(username__startswith=PREFIXO).delete()
        self.stdout.write(f"Dados de exemplo anteriores removidos ({pedidos} pedido(s)).")

    def _usuario(self, username, nome, sobrenome, tipo):
        usuario, criado = User.objects.get_or_create(
            username=username,
            defaults={"first_name": nome, "last_name": sobrenome},
        )
        if criado:
            usuario.set_password(SENHA)
            usuario.save()
        perfil, _ = PerfilUsuario.objects.get_or_create(usuario=usuario)
        perfil.tipo = tipo
        perfil.matricula = username
        perfil.save()
        return usuario

    def _produtos(self, rng):
        """Produtos ativos com um peso de popularidade e o produto desativado."""
        ativos = list(Produto.objects.filter(ativo=True))
        rng.shuffle(ativos)
        # Popularidade em escada: os primeiros do sorteio vendem bem mais.
        ativos = [(p, 1 / (posicao + 1) ** 0.8) for posicao, p in enumerate(ativos)]

        desativado = None
        categoria = Categoria.objects.filter(nome="Doces").first() or Categoria.objects.first()
        if categoria:
            desativado, _ = Produto.objects.get_or_create(
                categoria=categoria,
                nome=PRODUTO_DESATIVADO,
                defaults={
                    "descricao": "Saiu do cardápio (produto de exemplo).",
                    "preco": Decimal("7.00"),
                    "estoque": 0,
                    "ativo": False,
                },
            )
        return ativos, desativado

    # ---------------------------------------------------------------- pedidos

    def _criar_pedidos(self, rng, opcoes, alunos, cantina, ativos, desativado):
        agora = timezone.localtime()
        hoje = agora.date()
        historicos = []
        contagem = {status: 0 for status in Pedido.Status.values}
        ganhos = Decimal("0.00")

        for atras in range(opcoes["dias"] - 1, -1, -1):
            dia = hoje - timedelta(days=atras)
            if dia.weekday() >= 5 and not opcoes["fins_de_semana"]:
                continue

            media = opcoes["por_dia"]
            quantos = rng.randint(max(1, media // 2), media + media // 2)
            horarios = sorted(self._horario(rng, dia) for _ in range(quantos))
            # Hoje: nada de pedido no futuro.
            trabalhos = [(h, None) for h in horarios if h <= agora - timedelta(minutes=1)]
            if dia == hoje:
                # Sempre há 3 pedidos em andamento, para testar o painel e o "em andamento".
                trabalhos += [
                    (agora - timedelta(minutes=minutos), destino)
                    for minutos, destino in (
                        (1, Pedido.Status.PENDENTE),
                        (5, Pedido.Status.EM_PREPARACAO),
                        (9, Pedido.Status.PRONTO),
                    )
                ]

            usar_desativado = desativado is not None and atras > DIAS_SEM_PRODUTO_DESATIVADO
            for inicio, destino in trabalhos:
                aluno = rng.choices(alunos, weights=PESOS_ALUNOS)[0]
                itens = self._sortear_itens(rng, ativos, desativado if usar_desativado else None)
                eventos, quem_cancelou = self._linha_do_tempo(rng, inicio, agora, destino)
                status_final = eventos[-1][0] if eventos else Pedido.Status.PENDENTE

                total = sum(qtd * produto.preco for produto, qtd in itens)
                pedido = Pedido.objects.create(
                    usuario=aluno,
                    observacao=rng.choice(OBSERVACOES) if rng.random() < 0.15 else "",
                )
                ItemPedido.objects.bulk_create([
                    ItemPedido(pedido=pedido, produto=p, quantidade=q, preco=p.preco)
                    for p, q in itens
                ])

                cancelado = status_final == Pedido.Status.CANCELADO
                pela_cantina = cancelado and quem_cancelou == "cantina"
                # update() não passa por Pedido.save: assim a data e o status ficam
                # como escolhidos e o estoque não é mexido.
                Pedido.objects.filter(pk=pedido.pk).update(
                    data=inicio,
                    atualizado_em=eventos[-1][1] if eventos else inicio,
                    status=status_final,
                    total=total,
                    cancelado_por=(cantina if pela_cantina else aluno) if cancelado else None,
                    justificativa_cancelamento=rng.choice(JUSTIFICATIVAS) if pela_cantina else "",
                    reembolsado=pela_cantina,
                )

                # O save() criou uma entrada "pendente" com a data de agora: troca pela linha do tempo.
                HistoricoStatus.objects.filter(pedido=pedido).delete()
                etapas = [(Pedido.Status.PENDENTE, inicio)] + [
                    (s, t) for s, t in eventos
                ]
                for status, quando in etapas:
                    historicos.append(
                        (HistoricoStatus(pedido=pedido, status=status), quando)
                    )

                contagem[status_final] += 1
                if status_final == Pedido.Status.ENTREGUE:
                    ganhos += total

        # auto_now_add ignora a data na criação: cria e depois grava as datas certas.
        objetos = [h for h, _ in historicos]
        HistoricoStatus.objects.bulk_create(objetos)
        for objeto, (_, quando) in zip(objetos, historicos):
            objeto.data = quando
        HistoricoStatus.objects.bulk_update(objetos, ["data"])
        return {"contagem": contagem, "ganhos": ganhos}

    def _horario(self, rng, dia):
        """Horário do pedido, com picos no recreio da manhã e no almoço."""
        pico = rng.choice([7.5, 9.5, 9.5, 12.0, 12.0, 15.5])
        hora = min(max(rng.gauss(pico, 0.5), 7.0), 17.5)
        naive = datetime.combine(dia, time()) + timedelta(seconds=int(hora * 3600))
        return timezone.make_aware(naive)

    def _sortear_itens(self, rng, ativos, desativado):
        """Entre 1 e 4 produtos diferentes, cada um com quantidade de 1 a 3."""
        disponiveis = list(ativos)
        if desativado is not None:
            disponiveis.append((desativado, 0.5))

        n = min(len(disponiveis), rng.choices([1, 2, 3, 4], weights=[35, 35, 20, 10])[0])
        escolhidos = []
        for _ in range(n):
            produto, _peso = rng.choices(
                disponiveis, weights=[peso for _, peso in disponiveis]
            )[0]
            escolhidos.append((produto, rng.choices([1, 2, 3], weights=[70, 22, 8])[0]))
            disponiveis = [d for d in disponiveis if d[0].pk != produto.pk]
        return escolhidos

    def _linha_do_tempo(self, rng, inicio, agora, destino=None):
        """Eventos depois do "pendente", sem passar do horário atual.

        Com `destino`, o pedido para exatamente nessa etapa aberta (sem cancelar).
        Devolve (lista de (status, quando), quem_cancelou).
        """
        if destino is not None:
            etapas = [(Pedido.Status.EM_PREPARACAO, 2), (Pedido.Status.PRONTO, 5)]
            ate = {
                Pedido.Status.PENDENTE: 0,
                Pedido.Status.EM_PREPARACAO: 1,
                Pedido.Status.PRONTO: 2,
            }[destino]
            return [(s, inicio + timedelta(minutes=m)) for s, m in etapas[:ate]], None

        passo1 = rng.randint(2, 4)
        passo2 = passo1 + rng.randint(3, 6)
        passo3 = passo2 + rng.randint(2, 5)
        fluxo = [
            (Pedido.Status.EM_PREPARACAO, passo1),
            (Pedido.Status.PRONTO, passo2),
            (Pedido.Status.ENTREGUE, passo3),
        ]

        quem = None
        if rng.random() < 0.12:
            # O aluno só cancela pendente; a cantina cancela em qualquer etapa aberta.
            quem = "cantina" if rng.random() < 0.6 else "aluno"
            feitos = rng.choice([0, 0, 1, 2]) if quem == "cantina" else 0
            ultimo = fluxo[feitos - 1][1] if feitos else 0
            fluxo = fluxo[:feitos] + [(Pedido.Status.CANCELADO, ultimo + rng.randint(1, 5))]

        idade = (agora - inicio).total_seconds() / 60
        eventos = [
            (status, inicio + timedelta(minutes=minutos))
            for status, minutos in fluxo
            if minutos <= idade
        ]
        return eventos, quem

    # ----------------------------------------------------------------- saída

    def _resumo(self, criados):
        contagem = criados["contagem"]
        total = sum(contagem.values())
        rotulos = dict(Pedido.Status.choices)
        self.stdout.write(self.style.SUCCESS(f"{total} pedido(s) de exemplo criado(s):"))
        for status, qtd in contagem.items():
            if qtd:
                self.stdout.write(f"  - {rotulos[status]}: {qtd}")
        ganhos = f"{criados['ganhos']:.2f}".replace(".", ",")
        self.stdout.write(f"Ganhos (pedidos entregues): R$ {ganhos}")
        self.stdout.write(
            f"Alunos de exemplo: DEMO001 a DEMO008 | funcionário: {FUNCIONARIO[0]} | senha: {SENHA}"
        )