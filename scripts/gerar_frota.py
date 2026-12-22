#!/usr/bin/env python3
"""Gera public/frota/frota.json: ficha de cada barca (edital) + estatísticas do histórico AIS.

Uso: python3 scripts/gerar_frota.py <viagens_barcas.csv> <resumo_por_barca.csv> > public/frota/frota.json
Os CSV são os dados abertos do projeto (pasta dados-publicos).
"""
import csv, json, statistics as st, sys
from collections import Counter

# Ficha das barcas: Anexo D do edital (SPTA-RJ) e fichas da UFRJ (Produto 6).
CLASSES = {
    "US2000": {"consumo_lh": 284.69, "capacidade": 2000, "vmax_classe_nos": 18, "construtor": "Estaleiro AFAI (China)",
               "linhas_edital": ["Praça XV – Arariboia"], "obs": "Dois conveses, climatizada. Só opera na Arariboia."},
    "HC18": {"consumo_lh": 112.714, "capacidade": 1300, "vmax_classe_nos": 18, "construtor": "Rodriquez Cantieri Navali (estaleiro da concessionária)",
             "linhas_edital": ["Arariboia", "Paquetá", "Cocotá"], "obs": "Dois conveses."},
    "Inace500": {"consumo_lh": 218.456, "capacidade": 500, "vmax_classe_nos": 18, "construtor": "INACE (Ceará)",
                 "linhas_edital": ["Arariboia", "Paquetá", "Charitas"], "obs": "Um convés."},
    "MC25": {"consumo_lh": 155.708, "capacidade": 237, "vmax_classe_nos": 28, "vserv_classe_nos": 25, "construtor": "Rodriquez Cantieri Navali (estaleiro da concessionária)",
             "linhas_edital": ["Charitas", "Paquetá", "Cocotá", "Arariboia (se preciso)"], "obs": "Catamarã rápido (CityCat 29, Rodriquez, 2005). 28 nós é o de prova de mar (Apolo I fez 28,1); 25 é a velocidade de serviço. É a classe da linha Charitas."},
    "Tradicional": {"consumo_lh": 70.882, "capacidade": 500, "vmax_classe_nos": 12, "construtor": "Maclaren (500) / Higgins (1000)",
                    "linhas_edital": ["Mangaratiba – Abraão", "Angra – Abraão"], "obs": "Divisão Sul (Baía da Ilha Grande)."},
}
# Consumo de diesel em litros/hora por classe: aba "Consumo de combustível" do Anexo VII (planilha orçamentária),
# fonte "Estudo UFRJ (Produto 7)". Tradicional 1000 (só a Itaipu) = 77,854; Tradicional 500 = 70,882.
# Ano de incorporação: infográfico "A frota atual" do jornal O Globo, 29/10/2015 (originais/barcas/PDF/29.pdf).
# O jornal não diz se é ano de construção ou de entrada na frota; a data exata não consta nos arquivos do edital.
# Brizamar, Charitas e Itaipu usam o ano de construção do Anexo D. Itacoatiara, Angra dos Reis: sem dado.
INCORP = {"GAVEA": 2006, "INGA II": 2006, "URCA III": 2008, "NEVES V": 2008, "CORCOVADO": 2014, "PAO DE ACUCAR": 2014,
          "ILHA GRANDE": 2015, "APOLO 1": 2005, "ZEUS I": 2004, "NETUNO": 2005, "HARPIA": 2003}
FROTA = [  # nome no AIS, nome de exibição, classe, extra
    ("CORCOVADO", "Corcovado", "US2000", {}), ("PAO DE ACUCAR", "Pão de Açúcar", "US2000", {}),
    ("ITACOATIARA", "Itacoatiara", "US2000", {}),
    ("GAVEA", "Gávea I", "HC18", {}), ("INGA II", "Ingá II", "HC18", {}), ("URCA III", "Urca III", "HC18", {}),
    ("NEVES V", "Neves V", "HC18", {}),
    ("ILHA GRANDE", "Ilha Grande", "Inace500", {}), ("ANGRA DOS REIS", "Angra dos Reis", "Inace500", {}),
    ("APOLO 1", "Apolo I", "MC25", {}), ("ZEUS I", "Zeus I", "MC25", {}), ("NETUNO", "Netuno I", "MC25", {}),
    ("CHARITAS", "Charitas", "Tradicional", {"ano": 1986, "obs": "Construída em 1986. No AIS faz Cocotá nos dias úteis."}),
    ("BRIZAMAR", "Brizamar", "Tradicional", {"ano": 1986}),
    ("ITAIPU", "Itaipu", "Tradicional", {"consumo_lh": 77.854, "ano": 1951, "capacidade": 1000, "obs": "Construída em 1951, a mais antiga da frota."}),
    ("HARPIA", "Harpia", None, {"classe_nome": "Reserva", "obs": "Reserva da linha Charitas; no AIS faz Arariboia e Charitas."}),
]

def f(x):
    try: return float(x)
    except (TypeError, ValueError): return None

def main(viagens_csv, resumo_csv):
    viagens = [r for r in csv.DictReader(open(viagens_csv, encoding="utf-8"))
               if r["reposicionamento"] == "nao" and r["dados_confiaveis"] == "sim"]
    resumo = {r["barca"]: r for r in csv.DictReader(open(resumo_csv, encoding="utf-8"))}
    out = {"periodo": "27/11 a 18/12/2026", "fonte": "Edital SPTA-RJ (Anexo D) e histórico AIS do barcas.rio", "barcas": []}
    for ais, nome, cls, extra in FROTA:
        vs = [v for v in viagens if v["barca"] == ais]
        info = dict(CLASSES.get(cls, {}))
        info.update({k: v for k, v in extra.items() if k != "obs"})
        obs = extra.get("obs") or info.pop("obs", "")
        linhas = Counter()
        for v in vs:
            outra = v["destino"] if v["origem"] == "Praça XV" else v["origem"]
            linhas[outra if "Praça XV" in (v["origem"], v["destino"]) else f'{v["origem"]}–{v["destino"]}'] += 1
        vel = [f(v["velocidade_media_nos"]) for v in vs if f(v["velocidade_media_nos"])]
        vmx = [f(v["velocidade_maxima_nos"]) for v in vs if f(v["velocidade_maxima_nos"])]
        dur = [f(v["duracao_min"]) for v in vs if f(v["duracao_min"])]
        r = resumo.get(ais, {})
        out["barcas"].append({
            "ais": ais, "nome": nome, "classe": extra.get("classe_nome") or cls, "capacidade": info.get("capacidade"),
            "construtor": info.get("construtor"), "ano": info.get("ano"), "incorporacao_ano": INCORP.get(ais), "consumo_lh": extra.get("consumo_lh", info.get("consumo_lh")), "vmax_classe_nos": info.get("vmax_classe_nos"), "vserv_classe_nos": info.get("vserv_classe_nos"),
            "linhas_edital": info.get("linhas_edital", []), "obs": obs, "mmsi": r.get("mmsi"),
            "viagens": len(vs),
            "linhas_observadas": [{"linha": k, "viagens": n} for k, n in linhas.most_common()],
            "vel_media_nos": round(st.mean(vel), 1) if vel else None,
            "vel_pico_nos": round(max(vmx), 1) if vmx else None,
            "duracao_mediana_min": round(st.median(dur), 1) if dur else None,
            "parada_mediana_min": f(r.get("mediana_parada_estacao_min")),
            "horas_navegando": f(r.get("horas_navegando_em_viagens")),
            "horas_paradas": f(r.get("horas_paradas_em_estacoes")),
        })
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main(*sys.argv[1:3])
