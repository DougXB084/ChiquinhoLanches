from django import forms

from core.models import Pedido


class FiltroHistoricoForm(forms.Form):
    """Filtros do histórico de pedidos (todos opcionais)."""

    dia = forms.DateField(
        label="Dia",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    aluno = forms.CharField(
        label="Aluno (nome ou matrícula)",
        required=False,
        max_length=100,
        widget=forms.TextInput(attrs={"placeholder": "Ex.: Ana ou 2024001"}),
    )
    valor_min = forms.DecimalField(
        label="Valor mínimo (R$)",
        required=False,
        min_value=0,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "0,00"}),
    )
    valor_max = forms.DecimalField(
        label="Valor máximo (R$)",
        required=False,
        min_value=0,
        localize=True,
        widget=forms.TextInput(attrs={"inputmode": "decimal", "placeholder": "0,00"}),
    )
    status = forms.ChoiceField(
        label="Situação",
        required=False,
        choices=[("", "Todas")] + list(Pedido.Status.choices),
    )

    def clean(self):
        dados = super().clean()
        minimo, maximo = dados.get("valor_min"), dados.get("valor_max")
        if minimo is not None and maximo is not None and minimo > maximo:
            self.add_error("valor_max", "O valor máximo não pode ser menor que o mínimo.")
        return dados


class FiltroRelatorioForm(forms.Form):
    """Período do relatório: data inicial e data final (obrigatórias)."""

    inicio = forms.DateField(
        label="Data inicial",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    fim = forms.DateField(
        label="Data final",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get("inicio"), dados.get("fim")
        if inicio and fim and fim < inicio:
            self.add_error("fim", "A data final não pode ser anterior à data inicial.")
        return dados
