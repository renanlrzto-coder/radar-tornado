#!/usr/bin/env python3
"""
Radar Tornádico Sul - v4
------------------------
Compara três modelos de previsão (GFS, ICON e ECMWF, via Open-Meteo, grátis e
sem chave) e calcula, hora a hora, os ingredientes clássicos de tornado:

  - CAPE de superfície (instabilidade)
  - CIN (inibição / "tampa")
  - LCL (altura da base da nuvem)
  - Cisalhamento 0-6 km (organização em supercélula)
  - Helicidade 0-1 km (SRH), movimento de Bunkers para o Hemisfério Sul
  - STP (Significant Tornado Parameter), que combina tudo

Gera um painel no navegador com mapa, comparação entre modelos, gráficos
hora a hora por cidade e radar de chuva ao vivo (RainViewer).

IMPORTANTE: o resultado indica se a ATMOSFERA está favorável a tornados.
Não é a probabilidade de um tornado acontecer. Siga os alertas oficiais
(Defesa Civil, INMET, Epagri/Ciram, Simepar, MetSul).

Uso:
    pip install requests
    python radar_tornado.py                     # 3 dias, 3 modelos, abre o painel
    python radar_tornado.py --dias 5            # mais dias (até 7)
    python radar_tornado.py --modelos gfs,icon  # escolher modelos
    python radar_tornado.py --detalhe Chapecó   # hora a hora de uma cidade
    python radar_tornado.py --csv saida.csv     # salva tudo em CSV
    python radar_tornado.py --sem-mapa          # só a tabela no terminal
    python radar_tornado.py --sem-abrir --saida site/index.html   # usado no GitHub

Para trocar as cidades, edite a lista CIDADES abaixo.
"""
import argparse
import csv
import datetime
import json
import math
import os
import pathlib
import sys
import time
import webbrowser

try:
    import requests
except ImportError:
    sys.exit("Instale a biblioteca primeiro:  pip install requests")

# ----------------------------------------------------------------------------
# Cidades monitoradas (nome, latitude, longitude) - edite à vontade
# ----------------------------------------------------------------------------
CIDADES = [
    # Santa Catarina
    ("Chapecó", -27.10, -52.62),
    ("Xanxerê", -26.88, -52.40),
    ("Concórdia", -27.23, -52.03),
    ("São Miguel do Oeste", -26.73, -53.52),
    ("Maravilha", -26.77, -53.17),
    ("Joaçaba", -27.17, -51.50),
    ("Videira", -27.01, -51.15),
    ("Caçador", -26.78, -51.01),
    ("Curitibanos", -27.28, -50.58),
    ("Lages", -27.82, -50.33),
    ("Rio do Sul", -27.21, -49.64),
    ("Blumenau", -26.92, -49.07),
    ("Joinville", -26.30, -48.85),
    ("Florianópolis", -27.60, -48.55),
    ("Criciúma", -28.68, -49.37),
    # Paraná
    ("Pato Branco", -26.23, -52.67),
    ("Francisco Beltrão", -26.08, -53.06),
    ("Palmas", -26.48, -51.99),
    ("União da Vitória", -26.23, -51.09),
    ("Cascavel", -24.96, -53.46),
    ("Toledo", -24.72, -53.74),
    ("Foz do Iguaçu", -25.55, -54.59),
    ("Umuarama", -23.77, -53.33),
    ("Campo Mourão", -24.05, -52.38),
    ("Maringá", -23.42, -51.94),
    ("Londrina", -23.31, -51.16),
    ("Guarapuava", -25.39, -51.46),
    ("Ponta Grossa", -25.09, -50.16),
    ("Curitiba", -25.43, -49.27),
    # Rio Grande do Sul
    ("Erechim", -27.63, -52.27),
    ("Frederico Westphalen", -27.36, -53.39),
    ("Palmeira das Missões", -27.90, -53.31),
    ("Santa Rosa", -27.87, -54.48),
    ("Santo Ângelo", -28.30, -54.26),
    ("Ijuí", -28.39, -53.91),
    ("Cruz Alta", -28.64, -53.61),
    ("Passo Fundo", -28.26, -52.41),
    ("Vacaria", -28.51, -50.93),
    ("Caxias do Sul", -29.17, -51.18),
    ("Lajeado", -29.47, -51.96),
    ("Santa Cruz do Sul", -29.72, -52.43),
    ("Santa Maria", -29.69, -53.81),
    ("Alegrete", -29.78, -55.79),
    ("Uruguaiana", -29.76, -57.09),
    ("Porto Alegre", -30.03, -51.23),
    ("Bagé", -31.33, -54.10),
    ("Pelotas", -31.77, -52.34),
]

# Modelos comparados: id curto -> (nome exibido, id na API do Open-Meteo)
MODELOS = {
    "gfs": ("GFS · EUA", "gfs_seamless"),
    "icon": ("ICON · Alemanha", "icon_seamless"),
    "ecmwf": ("ECMWF · Europa", "ecmwf_ifs025"),
}

BRT = datetime.timezone(datetime.timedelta(hours=-3))  # horário de Brasília
NIVEIS = [1000, 975, 950, 925, 900, 850, 800, 700, 600, 500, 400]
URL = "https://api.open-meteo.com/v1/forecast"
VARS_SUP = ["temperature_2m", "dew_point_2m", "cape", "convective_inhibition",
            "wind_speed_10m", "wind_direction_10m", "surface_pressure"]


# ----------------------------------------------------------------------------
# Download
# ----------------------------------------------------------------------------
def baixar(cidades, dias, modelo_api):
    hourly = list(VARS_SUP)
    for p in NIVEIS:
        hourly += [f"wind_speed_{p}hPa", f"wind_direction_{p}hPa",
                   f"geopotential_height_{p}hPa"]
    params = {
        "latitude": ",".join(str(c[1]) for c in cidades),
        "longitude": ",".join(str(c[2]) for c in cidades),
        "hourly": ",".join(hourly),
        "models": modelo_api,
        "wind_speed_unit": "ms",
        "timezone": "America/Sao_Paulo",
        "forecast_days": dias,
    }
    for tentativa in range(3):
        r = requests.get(URL, params=params, timeout=120)
        if r.status_code == 429:  # limite por minuto da API grátis
            print("    limite da API atingido, aguardando 60 s...")
            time.sleep(60)
            continue
        r.raise_for_status()
        dados = r.json()
        dados = dados if isinstance(dados, list) else [dados]
        sufixo = "_" + modelo_api
        for d in dados:  # alguns retornos vêm com o nome do modelo no fim da variável
            d["hourly"] = {k[:-len(sufixo)] if k.endswith(sufixo) else k: v
                           for k, v in d.get("hourly", {}).items()}
        return dados
    raise requests.RequestException("API ocupada (limite de requisições). Tente em alguns minutos.")


def baixar_modelo(cidades, dias, modelo, lote=16):
    nome, api = MODELOS[modelo]
    dados = []
    for i in range(0, len(cidades), lote):
        parte = cidades[i:i + lote]
        print(f"  {nome}: cidades {i + 1}-{i + len(parte)} de {len(cidades)}")
        dados += baixar(parte, dias, api)
        time.sleep(4)  # respeita o limite gratuito do Open-Meteo
    return dados


# ----------------------------------------------------------------------------
# Meteorologia
# ----------------------------------------------------------------------------
def uv(vel, direcao):
    """Velocidade (m/s) e direção meteorológica (de onde vem) -> componentes u, v."""
    rad = math.radians(direcao)
    return -vel * math.sin(rad), -vel * math.cos(rad)


def interp(perfil, z):
    """Interpola (u, v) na altura z (m acima do solo). perfil = [(z, u, v)] ordenado."""
    if z <= perfil[0][0]:
        return perfil[0][1], perfil[0][2]
    for (z1, u1, v1), (z2, u2, v2) in zip(perfil, perfil[1:]):
        if z1 <= z <= z2:
            f = (z - z1) / (z2 - z1) if z2 > z1 else 0
            return u1 + f * (u2 - u1), v1 + f * (v2 - v1)
    return perfil[-1][1], perfil[-1][2]


def camada(perfil, z0, z1, passo=250):
    """Lista de (u, v) a cada 'passo' metros entre z0 e z1."""
    n = int((z1 - z0) / passo)
    return [interp(perfil, z0 + i * passo) for i in range(n + 1)]


def movimento_bunkers(perfil, hemisferio_sul=True):
    """Movimento de supercélula (Bunkers). No HS a célula tornádica desvia à esquerda."""
    media = camada(perfil, 0, 6000)
    mu = sum(p[0] for p in media) / len(media)
    mv = sum(p[1] for p in media) / len(media)
    baixo = camada(perfil, 0, 500, 100)
    alto = camada(perfil, 5500, 6000, 100)
    su = sum(p[0] for p in alto) / len(alto) - sum(p[0] for p in baixo) / len(baixo)
    sv = sum(p[1] for p in alto) / len(alto) - sum(p[1] for p in baixo) / len(baixo)
    mod = math.hypot(su, sv) or 1e-6
    du, dv = 7.5 * sv / mod, -7.5 * su / mod  # desvio para a direita
    if hemisferio_sul:
        du, dv = -du, -dv
    return mu + du, mv + dv


def helicidade(perfil, cx, cy, topo=1000):
    """SRH (m²/s²) de 0 a 'topo' metros relativa ao movimento (cx, cy)."""
    pts = camada(perfil, 0, topo, 100)
    srh = 0.0
    for (u1, v1), (u2, v2) in zip(pts, pts[1:]):
        srh += (u2 - cx) * (v1 - cy) - (u1 - cx) * (v2 - cy)
    return srh


def stp(cape, cin, lcl, srh, bwd):
    """Significant Tornado Parameter (camada fixa, Thompson et al.)."""
    t_cape = cape / 1500
    t_lcl = 1.0 if lcl < 1000 else 0.0 if lcl > 2000 else (2000 - lcl) / 1000
    t_srh = srh / 150
    t_bwd = 0.0 if bwd < 12.5 else min(bwd, 30) / 20
    t_cin = 1.0 if cin > -50 else 0.0 if cin < -200 else (200 + cin) / 150
    return max(0.0, t_cape * t_lcl * t_srh * t_bwd * t_cin)


def classificar(v):
    if v >= 3:
        return "MUITO FAVORÁVEL"
    if v >= 1:
        return "FAVORÁVEL"
    if v >= 0.3:
        return "Marginal"
    return "baixo"


# ----------------------------------------------------------------------------
# Processamento
# ----------------------------------------------------------------------------
def processar(d):
    """Retorna {hora: [stp, cape, cin, srh, cisalhamento, lcl]} para um ponto."""
    h = d.get("hourly", {})
    horas = h.get("time", [])
    n = len(horas)
    vazio = [None] * n
    g = lambda k, i: (h.get(k) or vazio)[i]
    elev = d.get("elevation", 0) or 0
    out = {}
    for i, hora in enumerate(horas):
        t, td, cape = g("temperature_2m", i), g("dew_point_2m", i), g("cape", i)
        vs, ds = g("wind_speed_10m", i), g("wind_direction_10m", i)
        if None in (t, td, cape, vs, ds):
            continue
        cin = -abs(g("convective_inhibition", i) or 0)
        psfc = g("surface_pressure", i) or 1013
        perfil = [(10, *uv(vs, ds))]
        for p in NIVEIS:
            vel, dr, gh = (g(f"wind_speed_{p}hPa", i), g(f"wind_direction_{p}hPa", i),
                           g(f"geopotential_height_{p}hPa", i))
            if None in (vel, dr, gh) or p > psfc:
                continue
            z = gh - elev
            if z > perfil[-1][0] + 20:
                perfil.append((z, *uv(vel, dr)))
        if perfil[-1][0] < 6000 or len(perfil) < 4:
            continue
        lcl = max(0.0, 125 * (t - td))
        u6, v6 = interp(perfil, 6000)
        bwd = math.hypot(u6 - perfil[0][1], v6 - perfil[0][2])
        cx, cy = movimento_bunkers(perfil)
        srh = -helicidade(perfil, cx, cy)  # HS: helicidade negativa é a tornádica
        out[hora.replace("T", " ")] = [round(stp(cape, cin, lcl, srh, bwd), 2), round(cape),
                                       round(cin), round(srh), round(bwd, 1), round(lcl)]
    return out


def media_stp(res, nome, hora, modelos):
    vals = [res[m][nome][hora][0] for m in modelos if hora in res[m].get(nome, {})]
    return (sum(vals) / len(vals), vals) if vals else (None, [])


def tabela(cab, linhas):
    larg = [max(len(str(x)) for x in col) for col in zip(cab, *linhas)]
    fmt = " | ".join("{:<%d}" % w for w in larg)
    print(fmt.format(*cab))
    print("-+-".join("-" * w for w in larg))
    for l in linhas:
        print(fmt.format(*l))


def fmt(v):
    return "-" if v is None else f"{v:.2f}"


# ----------------------------------------------------------------------------
# Painel HTML
# ----------------------------------------------------------------------------
def gerar_painel(res, modelos, horas, arquivo="painel_tornado.html"):
    cidades = []
    for nome, lat, lon in CIDADES:
        m = {}
        for mod in modelos:
            serie = res[mod].get(nome, {})
            if serie:
                m[mod] = [serie.get(h) for h in horas]
        if m:
            cidades.append({"n": nome, "lat": lat, "lon": lon, "m": m})
    dados = {
        "gerado": datetime.datetime.now(BRT).strftime("%d/%m/%Y %H:%M"),
        "horas": horas,
        "modelos": [{"id": k, "nome": MODELOS[k][0]} for k in modelos],
        "cidades": cidades,
    }
    js = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    caminho = os.path.abspath(arquivo)
    with open(caminho, "w", encoding="utf-8") as f:
        f.write(PAINEL_HTML.replace("__DADOS__", js))
    return caminho


# ----------------------------------------------------------------------------
# Programa principal
# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Radar Tornádico Sul (GFS, ICON, ECMWF)")
    ap.add_argument("--dias", type=int, default=3, help="dias de previsão (1-7)")
    ap.add_argument("--modelos", default="gfs,icon,ecmwf", help="ex.: gfs,icon")
    ap.add_argument("--detalhe", help="mostra hora a hora de uma cidade")
    ap.add_argument("--csv", help="salva todas as horas neste arquivo CSV")
    ap.add_argument("--sem-mapa", action="store_true", help="não gera/abre o painel")
    ap.add_argument("--sem-abrir", action="store_true", help="gera o painel mas não abre o navegador")
    ap.add_argument("--saida", default="painel_tornado.html", help="nome do arquivo do painel")
    a = ap.parse_args()

    pedidos = [m.strip().lower() for m in a.modelos.split(",") if m.strip().lower() in MODELOS]
    if not pedidos:
        sys.exit("Modelos válidos: " + ", ".join(MODELOS))
    dias = max(1, min(a.dias, 7))
    print(f"Baixando {len(pedidos)} modelo(s) para {len(CIDADES)} cidades ({dias} dias)...\n")

    res = {}
    for mod in pedidos:
        try:
            dados = baixar_modelo(CIDADES, dias, mod)
        except requests.RequestException as e:
            print(f"  ! {MODELOS[mod][0]} indisponível agora ({e}). Seguindo sem ele.")
            continue
        r = {nome: processar(d) for (nome, _, _), d in zip(CIDADES, dados)}
        if any(r.values()):
            res[mod] = r
        else:
            print(f"  ! {MODELOS[mod][0]} não trouxe os dados necessários. Seguindo sem ele.")
    modelos = list(res)
    if not modelos:
        sys.exit("Nenhum modelo retornou dados. Verifique a internet e tente de novo.")

    horas = sorted({h for m in modelos for c in res[m].values() for h in c})

    # Resumo: pico da média entre modelos, por cidade
    resumo = []
    for nome, _, _ in CIDADES:
        melhor = None
        for h in horas:
            med, _ = media_stp(res, nome, h, modelos)
            if med is not None and (melhor is None or med > melhor[0]):
                melhor = (med, h)
        if melhor:
            med, h = melhor
            por = [res[m].get(nome, {}).get(h, [None])[0] for m in modelos]
            acima = sum(1 for v in por if v is not None and v >= 1)
            resumo.append([nome, h[5:], round(med, 2), classificar(med)] + [fmt(v) for v in por]
                          + [f"{acima}/{len([v for v in por if v is not None])}"])
    resumo.sort(key=lambda l: -l[2])

    print("\nPICO DO AMBIENTE TORNÁDICO (média dos modelos)\n")
    tabela(["Cidade", "Quando", "Média", "Nível"] + [m.upper() for m in modelos] + ["Modelos ≥1"],
           resumo)

    if a.detalhe:
        alvo = a.detalhe.lower()
        nome = next((c[0] for c in CIDADES if c[0].lower().startswith(alvo)), None)
        if not nome:
            print(f"\nCidade '{a.detalhe}' não está na lista.")
        else:
            linhas = []
            for h in horas:
                med, _ = media_stp(res, nome, h, modelos)
                if med is not None and med >= 0.1:
                    por = [res[m].get(nome, {}).get(h, [None])[0] for m in modelos]
                    linhas.append([h[5:], round(med, 2), classificar(med)] + [fmt(v) for v in por])
            print(f"\nDETALHE: {nome} (horas com média >= 0.1)\n")
            if linhas:
                tabela(["Hora", "Média", "Nível"] + [m.upper() for m in modelos], linhas)
            else:
                print("Nenhuma hora com sinal relevante.")

    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["modelo", "cidade", "hora", "stp", "cape", "cin", "srh_0_1km",
                        "cisalh_0_6km_ms", "lcl_m", "nivel"])
            for m in modelos:
                for nome, serie in res[m].items():
                    for h, x in sorted(serie.items()):
                        w.writerow([m, nome, h] + x + [classificar(x[0])])
        print(f"\nCSV salvo em {a.csv}")

    if not a.sem_mapa:
        pasta = os.path.dirname(os.path.abspath(a.saida))
        os.makedirs(pasta, exist_ok=True)
        caminho = gerar_painel(res, modelos, horas, a.saida)
        print(f"\nPainel salvo em {caminho}")
        if not a.sem_abrir:
            webbrowser.open(pathlib.Path(caminho).as_uri())

    print("\nLegenda: STP < 0.3 baixo | 0.3-1 marginal | 1-3 favorável | > 3 muito favorável")
    print("Indica ambiente favorável, não probabilidade. Siga os alertas oficiais.")


PAINEL_HTML = r"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Radar Tornádico Sul</title>
<meta name="theme-color" content="#141921">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="Radar Tornado">
<link rel="apple-touch-icon" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAIAAACyr5FlAAACPklEQVR42u3dwVEDMRBFwe8pYoJcID6CISq4cPTBxqZqNNMvAlbqWnu1krl8v79GulYZAsEhOASH4BAcgkNwCA7BITgkOASH4BAcgkNwCA7BITgEhwSH4BAcgkNwCA7BITgEh+CQ4BAcgkNwCA7BITgEh+AQHNrbS6O/5fPLfPz28ebOQUbr0ShjwUdjHGR0HZkigw9PK4JDcAgObcbRY7UnVsOa3jn46DoyZRTIaP+dg49+o3Hxr0PlaUVwCA7BITgEh+AQHIJDcEhpfG4lO/acnvMWqchwFefjmLRP/ZBrKaPpik7GMfVsS/vr8rQiOASH4BAcGb33uP11lXF0Red/rEzycci1lDF1FXFuRZ5WBIfgEByCQ3AIDsEhOCQ4lKHnVtJ7b+ast8dFRuyFXoGjw9wM8lFk8DEdR7f5GOHD04rgEByCQ3Dk2NWnEathZb8/GTs+VjrMyqAV9HKSjIw4tyJPK4JDcAgOwSE4BIfgEBwSHMricyv5nz2eU3/x0p3jCbt/p/4+PxzPmeNlPooMPuB43ryu8eFpRXAIDsEhONJy9++a1bBld47H53XTOum+j5VHZnfZCvrK7xx/m+N971acW5E7h+AQHIJDcAgOwSE4BIfgkOLcSm7YHLrvNYo7x83bhvcdUYHjng3lfMAhOASH4BAcgkNwCA7BkemHFaygw3FdAxlJnFuRO4fgEByCQ3AIDsEhOASH4JDgEByCQ3AIDsEhOASH4BAcEhyCQ3AIDsEhOASH4NDAfgAxl1zHFTjl4wAAAABJRU5ErkJggg==">
<link rel="icon" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAALQAAAC0CAIAAACyr5FlAAACPklEQVR42u3dwVEDMRBFwe8pYoJcID6CISq4cPTBxqZqNNMvAlbqWnu1krl8v79GulYZAsEhOASH4BAcgkNwCA7BITgkOASH4BAcgkNwCA7BITgEhwSH4BAcgkNwCA7BITgEh+CQ4BAcgkNwCA7BITgEh+AQHNrbS6O/5fPLfPz28ebOQUbr0ShjwUdjHGR0HZkigw9PK4JDcAgObcbRY7UnVsOa3jn46DoyZRTIaP+dg49+o3Hxr0PlaUVwCA7BITgEh+AQHIJDcEhpfG4lO/acnvMWqchwFefjmLRP/ZBrKaPpik7GMfVsS/vr8rQiOASH4BAcGb33uP11lXF0Red/rEzycci1lDF1FXFuRZ5WBIfgEByCQ3AIDsEhOCQ4lKHnVtJ7b+ast8dFRuyFXoGjw9wM8lFk8DEdR7f5GOHD04rgEByCQ3Dk2NWnEathZb8/GTs+VjrMyqAV9HKSjIw4tyJPK4JDcAgOwSE4BIfgEBwSHMricyv5nz2eU3/x0p3jCbt/p/4+PxzPmeNlPooMPuB43ryu8eFpRXAIDsEhONJy9++a1bBld47H53XTOum+j5VHZnfZCvrK7xx/m+N971acW5E7h+AQHIJDcAgOwSE4BIfgkOLcSm7YHLrvNYo7x83bhvcdUYHjng3lfMAhOASH4BAcgkNwCA7BkemHFaygw3FdAxlJnFuRO4fgEByCQ3AIDsEhOASH4JDgEByCQ3AIDsEhOASH4BAcEhyCQ3AIDsEhOASH4NDAfgAxl1zHFTjl4wAAAABJRU5ErkJggg==">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
:root{--bg:#0d1015;--pn:#141921;--pn2:#1a2029;--ln:#252d38;--tx:#e7ebf0;--mu:#8a95a4;--ac:#ff5a36;
--l0:#4a5462;--l1:#f5c542;--l2:#ff8a3d;--l3:#ff3b4e}
*{box-sizing:border-box;min-width:0}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--tx);font:14px/1.45 Inter,system-ui,"Segoe UI",sans-serif;display:flex;flex-direction:column;overflow:hidden}
button,select{font:inherit;color:inherit}
header{display:flex;align-items:center;gap:20px;padding:12px 20px;padding-top:max(12px,env(safe-area-inset-top));border-bottom:1px solid var(--ln);background:var(--pn);flex-wrap:wrap}
.marca{display:flex;align-items:center;gap:10px;margin-right:auto}
.marca h1{font-size:17px;font-weight:700;margin:0;letter-spacing:-.01em}
.marca p{margin:0;color:var(--mu);font-size:12px}
.grupo{display:flex;flex-direction:column;gap:4px}
.grupo label{font-size:11px;color:var(--mu)}
.seg{display:flex;background:var(--bg);border:1px solid var(--ln);border-radius:9px;padding:3px;gap:2px}
.seg button{background:none;border:0;padding:6px 11px;border-radius:6px;cursor:pointer;color:var(--mu);font-weight:500;white-space:nowrap}
.seg button:hover{color:var(--tx)}
.seg button.on{background:var(--pn2);color:var(--tx);box-shadow:0 0 0 1px var(--ln)}
.seg .dm{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}
.upd{font-size:12px;color:var(--mu);text-align:right}
.upd b{display:block;color:var(--tx);font-weight:600;font-size:13px}
main{flex:1;display:grid;grid-template-columns:400px minmax(0,1fr);min-height:0}
aside{border-right:1px solid var(--ln);overflow:auto;background:var(--pn)}
.sec{padding:16px 18px;border-bottom:1px solid var(--ln)}
.sec h2{font-size:12px;font-weight:600;color:var(--mu);margin:0 0 10px}
.dest{display:flex;justify-content:space-between;align-items:flex-end;gap:12px}
.dest .nm{font-size:20px;font-weight:700;line-height:1.15}
.dest .qd{color:var(--mu);font-size:13px;margin-top:2px}
.big{font-size:38px;font-weight:700;line-height:1;font-variant-numeric:tabular-nums}
.badge{display:inline-block;padding:3px 9px;border-radius:99px;font-size:12px;font-weight:600;color:#111}
.cont{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:14px}
.cont div{background:var(--bg);border:1px solid var(--ln);border-radius:8px;padding:8px;text-align:center}
.cont b{display:block;font-size:18px}
.cont span{font-size:11px;color:var(--mu)}
table{width:100%;border-collapse:collapse}
th{font-size:11px;font-weight:500;color:var(--mu);text-align:left;padding:6px 6px;border-bottom:1px solid var(--ln);position:sticky;top:0;background:var(--pn)}
td{padding:8px 6px;border-bottom:1px solid var(--ln);white-space:nowrap}
td.r,th.r{text-align:right;font-variant-numeric:tabular-nums}
tbody tr{cursor:pointer}tbody tr:hover td{background:var(--pn2)}
.pt{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:7px;vertical-align:middle}
.cc{display:inline-flex;gap:3px;vertical-align:middle}
.cc i{width:8px;height:14px;border-radius:2px;display:block}
.volta{background:none;border:0;color:var(--mu);cursor:pointer;padding:0;margin-bottom:10px;font-size:13px}
.volta:hover{color:var(--tx)}
.mods{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:14px}
.mods div{background:var(--bg);border:1px solid var(--ln);border-radius:8px;padding:8px 10px}
.mods span{font-size:11px;color:var(--mu);display:flex;align-items:center;gap:5px}
.mods b{font-size:17px;font-variant-numeric:tabular-nums}
.graf{margin-bottom:14px}
.gt{display:flex;justify-content:space-between;font-size:12px;font-weight:600;margin-bottom:4px}
.gt span{color:var(--mu);font-weight:400}
.graf svg{display:block;width:100%;overflow:visible}
.legm{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--mu);margin-bottom:12px}
.legm span{display:flex;align-items:center;gap:5px}
.legm i{width:14px;height:3px;border-radius:2px;display:block}
.nota{font-size:12px;color:var(--mu);line-height:1.5}
.mapa-box{position:relative;min-height:0}
#mapa{position:absolute;inset:0;background:#0b0e12}
.flut{position:absolute;z-index:500;background:rgba(20,25,33,.94);border:1px solid var(--ln);border-radius:12px;backdrop-filter:blur(6px)}
#linha{left:14px;right:14px;bottom:14px;padding:10px 14px;display:flex;align-items:center;gap:12px}
#linha .ql{min-width:150px;font-weight:600;font-variant-numeric:tabular-nums}
#linha .ql small{display:block;color:var(--mu);font-weight:400;font-size:11px}
#linha input{flex:1;accent-color:var(--ac)}
.ib{background:var(--pn2);border:1px solid var(--ln);border-radius:8px;width:36px;height:36px;cursor:pointer;display:grid;place-items:center;flex:none}
.ib:hover{border-color:var(--mu)}
#camadas{top:14px;right:14px;padding:12px 14px;width:220px}
#camadas h3{font-size:11px;color:var(--mu);font-weight:500;margin:0 0 6px}
#camadas select{width:100%;background:var(--bg);border:1px solid var(--ln);border-radius:7px;padding:6px 8px;margin-bottom:12px}
.tg{display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none}
.tg input{accent-color:var(--ac);width:16px;height:16px}
#radInfo{font-size:11px;color:var(--mu);margin-top:6px}
#legenda{left:14px;bottom:86px;padding:10px 12px;font-size:12px}
.leaflet-top.leaflet-left{top:4px;left:4px}
#legenda div{display:flex;align-items:center;gap:7px;margin:3px 0}
.leaflet-popup-content-wrapper,.leaflet-popup-tip{background:var(--pn);color:var(--tx);border:1px solid var(--ln)}
.leaflet-popup-content{margin:10px 12px;font:13px/1.5 Inter,system-ui,sans-serif}
.leaflet-container a.leaflet-popup-close-button{color:var(--mu)}
.leaflet-control-attribution{background:rgba(13,16,21,.8)!important;color:var(--mu)!important}
.leaflet-control-attribution a{color:var(--tx)!important}
.rot{background:none;border:0;color:#cfd6df;font-size:11px;font-weight:500;text-shadow:0 1px 2px #000,0 0 3px #000;white-space:nowrap}
@media(max-width:860px){
 body{overflow:auto;height:auto}
 main{grid-template-columns:1fr;grid-template-rows:62vh auto}
 .mapa-box{order:-1}aside{border:0}
 #camadas{width:190px;padding:10px 12px}#legenda{display:none}.leaflet-control-zoom{display:none}
 header{gap:10px 14px;padding:12px 14px}.marca{flex-basis:100%}.grupo label{display:none}.upd{margin-left:auto}
 #linha{flex-wrap:wrap}#linha .ql{min-width:0;flex:1}
 #linha input{flex-basis:100%;order:5}
}
</style></head><body>
<header>
  <div class="marca">
    <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><rect width="30" height="30" rx="8" fill="#ff5a36"/>
      <path d="M7 8h16M9 12h12M11 16h8M13 20h4M14.5 24h1" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></svg>
    <div><h1>Radar Tornádico Sul</h1><p>Ambiente para tornados · comparação de modelos</p></div>
  </div>
  <div class="grupo"><label>Modelo</label><div class="seg" id="segMod"></div></div>
  <div class="grupo"><label>Exibição</label><div class="seg" id="segModo">
    <button data-v="pico" class="on">Pico do período</button><button data-v="hora">Hora a hora</button></div></div>
  <div class="upd">Atualizado<b id="gerado"></b></div>
</header>
<main>
  <aside>
    <div id="vLista">
      <div class="sec" id="resumo"></div>
      <div class="sec" style="padding-top:8px;padding-bottom:4px">
        <table><thead><tr><th>Cidade</th><th>Quando</th><th class="r">STP</th><th class="r" title="Nível de cada modelo">Modelos</th></tr></thead>
        <tbody id="lista"></tbody></table>
      </div>
      <div class="sec nota">STP = Significant Tornado Parameter. Acima de 1 indica atmosfera favorável a tornados; <b>não</b> é probabilidade de ocorrência. Modelos concordando aumentam a confiança. Siga os alertas da Defesa Civil e do INMET.</div>
    </div>
    <div id="vCidade" hidden></div>
  </aside>
  <div class="mapa-box">
    <div id="mapa"></div>
    <div class="flut" id="legenda">
      <div><span class="pt" style="background:var(--l3)"></span>Muito favorável · &gt; 3</div>
      <div><span class="pt" style="background:var(--l2)"></span>Favorável · 1 a 3</div>
      <div><span class="pt" style="background:var(--l1)"></span>Marginal · 0,3 a 1</div>
      <div><span class="pt" style="background:var(--l0)"></span>Baixo · &lt; 0,3</div>
    </div>
    <div class="flut" id="camadas">
      <h3>Fundo do mapa</h3><select id="selFundo"></select>
      <label class="tg"><input type="checkbox" id="chkRadar"> Radar de chuva ao vivo</label>
      <div id="radInfo">Últimas 2 h · cobertura parcial no Brasil</div>
      <label class="tg" style="margin-top:10px"><input type="checkbox" id="chkRot" checked> Nomes das cidades</label>
    </div>
    <div class="flut" id="linha">
      <button class="ib" id="bPlay" title="Animar">▶</button>
      <button class="ib" id="bAnt" title="Hora anterior">‹</button>
      <div class="ql" id="qlHora"></div>
      <input type="range" id="slider" min="0" value="0" aria-label="Hora da previsão">
      <button class="ib" id="bProx" title="Próxima hora">›</button>
    </div>
  </div>
</main>
<script>
{
const D = __DADOS__;
const H = D.horas, NH = H.length;
const COR = {gfs:"#4da3ff", icon:"#c38bff", ecmwf:"#35d49a", media:"#f2f4f7"};
const NOMEM = {media:"Média dos modelos"}; D.modelos.forEach(m => NOMEM[m.id] = m.nome);
const LV = v => v == null ? "#2c333d" : v >= 3 ? "#ff3b4e" : v >= 1 ? "#ff8a3d" : v >= .3 ? "#f5c542" : "#4a5462";
const NV = v => v == null ? "Sem dados" : v >= 3 ? "Muito favorável" : v >= 1 ? "Favorável" : v >= .3 ? "Marginal" : "Baixo";
const SEM = ["dom","seg","ter","qua","qui","sex","sáb"];
const dt = h => { const [d, t] = h.split(" "); const [y, m, dd] = d.split("-").map(Number); return {d: new Date(y, m - 1, dd), t, dd, m}; };
const fH = h => { const x = dt(h); return SEM[x.d.getDay()] + " " + String(x.dd).padStart(2,"0") + "/" + String(x.m).padStart(2,"0") + " · " + x.t; };
const fC = h => { const x = dt(h); return SEM[x.d.getDay()] + " " + x.t.slice(0, 2) + "h"; };
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const n2 = v => v == null ? "–" : v.toFixed(2).replace(".", ",");
const $ = id => document.getElementById(id);

// séries de STP por modelo e média
D.cidades.forEach(c => {
  c.ser = {};
  D.modelos.forEach(m => c.ser[m.id] = c.m[m.id] ? c.m[m.id].map(x => x ? x[0] : null) : Array(NH).fill(null));
  c.ser.media = H.map((_, i) => { let s = 0, n = 0; D.modelos.forEach(m => { const v = c.ser[m.id][i]; if (v != null) { s += v; n++; } }); return n ? s / n : null; });
});
const picoI = a => { let b = -1; a.forEach((v, i) => { if (v != null && (b < 0 || v > a[b])) b = i; }); return b; };

let modelo = D.modelos.length > 1 ? "media" : D.modelos[0].id, modo = "pico", iHora = 0, sel = -1, timer = null;
const hoje = new Date(), chave = hoje.getFullYear() + "-" + String(hoje.getMonth() + 1).padStart(2,"0") + "-" + String(hoje.getDate()).padStart(2,"0") + " " + String(hoje.getHours()).padStart(2,"0");
iHora = Math.max(0, H.findIndex(h => h >= chave));

// cabeçalho
$("gerado").textContent = D.gerado;
const opts = (D.modelos.length > 1 ? [{id:"media"}] : []).concat(D.modelos);
$("segMod").innerHTML = opts.map(m => `<button data-v="${m.id}"><span class="dm" style="background:${COR[m.id] || "#999"}"></span>${m.id === "media" ? "Média" : m.id.toUpperCase()}</button>`).join("");

// mapa
const mapa = L.map("mapa", {zoomControl: false, attributionControl: true}).setView([-27.2, -52], 6);
L.control.zoom({position: "topleft"}).addTo(mapa);
const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/";
const FUNDOS = [
  ["Escuro", () => L.layerGroup([L.tileLayer(ESRI + "Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}", {maxZoom: 16, attribution: "Esri"}),
                                  L.tileLayer(ESRI + "Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {maxZoom: 16})])],
  ["Ruas", () => L.tileLayer(ESRI + "World_Street_Map/MapServer/tile/{z}/{y}/{x}", {maxZoom: 18, attribution: "Esri"})],
  ["Satélite", () => L.tileLayer(ESRI + "World_Imagery/MapServer/tile/{z}/{y}/{x}", {maxZoom: 18, attribution: "Esri"})],
  ["Relevo", () => L.tileLayer(ESRI + "World_Topo_Map/MapServer/tile/{z}/{y}/{x}", {maxZoom: 18, attribution: "Esri"})],
  ["Escuro (CARTO)", () => L.tileLayer("https://{s}.basemap.cartocdn.com/dark_all/{z}/{x}/{y}.png", {maxZoom: 18, attribution: "&copy; OpenStreetMap &copy; CARTO"})]
];
$("selFundo").innerHTML = FUNDOS.map((f, i) => `<option value="${i}">${f[0]}</option>`).join("");
let fundo = null, fI = 0, ok = 0, err = 0;
function usarFundo(i, auto) {
  if (fundo) mapa.removeLayer(fundo);
  fI = i; ok = 0; err = 0; fundo = FUNDOS[i][1]();
  const cs = fundo.getLayers ? fundo.getLayers() : [fundo];
  cs.forEach(t => { t.on("tileload", () => ok++); t.on("tileerror", () => { err++; if (auto && err >= 4 && ok === 0 && fI < FUNDOS.length - 1) usarFundo(fI + 1, true); }); });
  fundo.addTo(mapa); fundo.bringToBack && fundo.bringToBack();
  $("selFundo").value = i;
}
usarFundo(0, true);
$("selFundo").onchange = e => usarFundo(+e.target.value, false);

// radar RainViewer (últimas 2 h)
let radar = null;
async function ligarRadar(on) {
  if (radar) { mapa.removeLayer(radar); radar = null; }
  if (!on) { $("radInfo").textContent = "Últimas 2 h · cobertura parcial no Brasil"; return; }
  $("radInfo").textContent = "Carregando radar...";
  try {
    const r = await fetch("https://api.rainviewer.com/public/weather-maps.json");
    const j = await r.json();
    const f = j.radar.past[j.radar.past.length - 1];
    radar = L.tileLayer(j.host + f.path + "/256/{z}/{x}/{y}/2/1_1.png",
      {opacity: .75, maxNativeZoom: 7, maxZoom: 18, zIndex: 300, attribution: '<a href="https://www.rainviewer.com/">RainViewer</a>'}).addTo(mapa);
    const t = new Date(f.time * 1000);
    $("radInfo").textContent = "Radar das " + String(t.getHours()).padStart(2,"0") + ":" + String(t.getMinutes()).padStart(2,"0") + " · cobertura parcial no Brasil";
  } catch (e) {
    $("radInfo").textContent = "Radar indisponível agora. Tente de novo mais tarde.";
    $("chkRadar").checked = false;
  }
}
$("chkRadar").onchange = e => ligarRadar(e.target.checked);

// marcadores
const marc = D.cidades.map((c, k) => {
  const mk = L.circleMarker([c.lat, c.lon], {radius: 8, weight: 1.5, color: "#0d1015", fillOpacity: .95}).addTo(mapa);
  mk.on("click", () => abrir(k));
  return mk;
});
const rotulos = D.cidades.map(c => L.marker([c.lat, c.lon], {interactive: false,
  icon: L.divIcon({className: "rot", html: esc(c.n), iconSize: null, iconAnchor: [-10, 7]})}));
function mostrarRotulos() { const on = $("chkRot").checked && mapa.getZoom() >= 7; rotulos.forEach(r => on ? r.addTo(mapa) : r.remove()); }
$("chkRot").onchange = mostrarRotulos; mapa.on("zoomend", mostrarRotulos);

// estado atual por cidade
function estado(c) {
  const s = c.ser[modelo];
  const i = modo === "pico" ? picoI(s) : iHora;
  return {i, v: i >= 0 ? s[i] : null};
}
function dotsModelos(c, i) {
  return `<span class="cc">${D.modelos.map(m => `<i title="${esc(m.nome)}: ${n2(i >= 0 ? c.ser[m.id][i] : null)}" style="background:${LV(i >= 0 ? c.ser[m.id][i] : null)}"></i>`).join("")}</span>`;
}

function render() {
  document.querySelectorAll("#segMod button").forEach(b => b.classList.toggle("on", b.dataset.v === modelo));
  document.querySelectorAll("#segModo button").forEach(b => b.classList.toggle("on", b.dataset.v === modo));
  $("slider").max = NH - 1; $("slider").value = iHora;
  $("qlHora").innerHTML = modo === "pico" ? `Pico do período<small>${fH(H[0]).split(" · ")[0]} a ${fH(H[NH - 1]).split(" · ")[0]}</small>` : `${fH(H[iHora])}<small>${esc(NOMEM[modelo])}</small>`;

  const L2 = D.cidades.map((c, k) => ({c, k, ...estado(c)}));
  L2.forEach(o => {
    marc[o.k].setStyle({fillColor: LV(o.v), radius: o.v >= 1 ? 12 : o.v >= .3 ? 9.5 : 7, weight: o.k === sel ? 3 : 1.5, color: o.k === sel ? "#fff" : "#0d1015"});
    if (o.v >= .3 || o.k === sel) marc[o.k].bringToFront();
    marc[o.k].bindTooltip(`<b>${esc(o.c.n)}</b> · STP ${n2(o.v)}${o.i >= 0 ? " · " + fC(H[o.i]) : ""}`, {direction: "top", offset: [0, -8]});
  });
  L2.sort((a, b) => (b.v ?? -1) - (a.v ?? -1));

  const cont = [0, 0, 0, 0];
  L2.forEach(o => { if (o.v != null) cont[o.v >= 3 ? 3 : o.v >= 1 ? 2 : o.v >= .3 ? 1 : 0]++; });
  const top = L2[0];
  $("resumo").innerHTML = `<h2>${modo === "pico" ? "Maior risco no período" : "Maior risco nesta hora"} · ${esc(NOMEM[modelo])}</h2>
    <div class="dest"><div><div class="nm">${esc(top.c.n)}</div><div class="qd">${top.i >= 0 ? fH(H[top.i]) : ""}</div>
    <div style="margin-top:8px"><span class="badge" style="background:${LV(top.v)}">${NV(top.v)}</span></div></div>
    <div style="text-align:right"><div class="big" style="color:${LV(top.v)}">${n2(top.v)}</div><div class="qd">STP</div></div></div>
    <div class="cont">${[["Muito fav.", 3], ["Favorável", 2], ["Marginal", 1], ["Baixo", 0]].map(([t, j]) =>
      `<div><b style="color:${["#8a95a4","#f5c542","#ff8a3d","#ff3b4e"][j]}">${cont[j]}</b><span>${t}</span></div>`).join("")}</div>`;

  $("lista").innerHTML = L2.map(o => `<tr data-k="${o.k}"><td><span class="pt" style="background:${LV(o.v)}"></span>${esc(o.c.n)}</td>
    <td style="color:var(--mu)">${o.i >= 0 ? fC(H[o.i]) : "–"}</td><td class="r"><b>${n2(o.v)}</b></td><td class="r">${dotsModelos(o.c, o.i)}</td></tr>`).join("");

  if (sel >= 0) detalhe();
}

// gráfico de linhas (SVG em pixels reais)
function grafico(titulo, unid, linhas, ref, marcador) {
  const W = Math.max(260, $("vCidade").clientWidth - 36), HH = 118, pl = 34, pr = 6, pt = 8, pb = 20;
  let max = ref ? ref * 1.25 : 0;
  linhas.forEach(l => l.v.forEach(v => { if (v != null && v > max) max = v; }));
  if (!max) max = 1;
  const x = i => pl + i * (W - pl - pr) / Math.max(1, NH - 1), y = v => pt + (HH - pt - pb) * (1 - Math.max(0, v) / max);
  let g = "";
  [0, max / 2, max].forEach(t => {
    g += `<line x1="${pl}" x2="${W - pr}" y1="${y(t)}" y2="${y(t)}" stroke="#252d38"/>`;
    g += `<text x="${pl - 6}" y="${y(t) + 4}" fill="#8a95a4" font-size="10" text-anchor="end">${t >= 100 ? Math.round(t) : t.toFixed(t < 10 ? 1 : 0).replace(".", ",")}</text>`;
  });
  H.forEach((h, i) => { if (h.endsWith("00:00") && i > 0) {
    g += `<line x1="${x(i)}" x2="${x(i)}" y1="${pt}" y2="${HH - pb}" stroke="#2f3845" stroke-dasharray="2 3"/>`;
  } if (h.endsWith("12:00")) { const d = dt(h); g += `<text x="${x(i)}" y="${HH - 5}" fill="#8a95a4" font-size="10" text-anchor="middle">${SEM[d.d.getDay()]} ${d.dd}</text>`; } });
  if (ref) g += `<line x1="${pl}" x2="${W - pr}" y1="${y(ref)}" y2="${y(ref)}" stroke="#ff8a3d" stroke-dasharray="4 4" opacity=".7"/>`;
  linhas.forEach(l => {
    let d = "", on = false;
    l.v.forEach((v, i) => { if (v == null) { on = false; return; } d += (on ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1); on = true; });
    g += `<path d="${d}" fill="none" stroke="${l.cor}" stroke-width="${l.grossa ? 2.4 : 1.6}" stroke-linejoin="round" ${l.trac ? 'stroke-dasharray="5 3"' : ""}/>`;
  });
  if (marcador >= 0) g += `<line x1="${x(marcador)}" x2="${x(marcador)}" y1="${pt}" y2="${HH - pb}" stroke="#fff" stroke-width="1.2" opacity=".85"/>`;
  return `<div class="graf"><div class="gt">${titulo}<span>${unid}</span></div><svg width="${W}" height="${HH}" viewBox="0 0 ${W} ${HH}">${g}</svg></div>`;
}

function detalhe() {
  const c = D.cidades[sel], st = estado(c), i = st.i;
  const ms = D.modelos.filter(m => c.m[m.id]);
  const serie = idx => ms.map(m => ({cor: COR[m.id], v: c.m[m.id].map(x => x ? x[idx] : null)}));
  const stpL = serie(0); if (ms.length > 1) stpL.push({cor: COR.media, v: c.ser.media, grossa: true, trac: true});
  const conc = ms.filter(m => i >= 0 && (c.ser[m.id][i] ?? 0) >= 1).length;
  $("vCidade").innerHTML = `<div class="sec">
    <button class="volta" id="bVolta">← Todas as cidades</button>
    <div class="dest"><div><div class="nm">${esc(c.n)}</div><div class="qd">${i >= 0 ? fH(H[i]) : "Sem dados"} · ${esc(NOMEM[modelo])}</div>
      <div style="margin-top:8px"><span class="badge" style="background:${LV(st.v)}">${NV(st.v)}</span></div></div>
      <div style="text-align:right"><div class="big" style="color:${LV(st.v)}">${n2(st.v)}</div><div class="qd">STP</div></div></div>
    <div class="mods">${ms.map(m => { const v = i >= 0 ? c.ser[m.id][i] : null; return `<div><span><i class="pt" style="background:${COR[m.id]};margin:0"></i>${m.id.toUpperCase()}</span><b style="color:${LV(v)}">${n2(v)}</b></div>`; }).join("")}</div>
    <p class="nota" style="margin:10px 0 0">${ms.length > 1 ? (conc === ms.length ? "Todos os modelos indicam ambiente favorável nesta hora: confiança alta." : conc ? conc + " de " + ms.length + " modelos indicam ambiente favorável: confiança moderada." : "Nenhum modelo passa de 1 nesta hora.") : ""}</p>
  </div>
  <div class="sec">
    <div class="legm">${ms.map(m => `<span><i style="background:${COR[m.id]}"></i>${esc(m.nome)}</span>`).join("")}${ms.length > 1 ? '<span><i style="background:#f2f4f7"></i>Média</span>' : ""}</div>
    ${grafico("STP · índice de tornado", "linha laranja = 1", stpL, 1, i)}
    ${grafico("CAPE · instabilidade", "J/kg · ref. 1000", serie(1), 1000, i)}
    ${grafico("Helicidade 0–1 km · rotação", "m²/s² · ref. 100", serie(3), 100, i)}
    ${grafico("Cisalhamento 0–6 km · organização", "m/s · ref. 20", serie(4), 20, i)}
    ${grafico("Base da nuvem (LCL)", "m · abaixo de 1000 favorece", serie(5), 1000, i)}
    <p class="nota">Clique em qualquer gráfico para ir até aquela hora.</p>
  </div>`;
  $("bVolta").onclick = () => { sel = -1; $("vCidade").hidden = true; $("vLista").hidden = false; render(); };
  $("vCidade").querySelectorAll(".graf svg").forEach(s => s.addEventListener("click", e => {
    const r = s.getBoundingClientRect(), W = r.width, px = e.clientX - r.left;
    iHora = Math.max(0, Math.min(NH - 1, Math.round((px - 34) / (W - 40) * (NH - 1)))); modo = "hora"; render();
  }));
}

function abrir(k) {
  sel = k; $("vLista").hidden = true; $("vCidade").hidden = false;
  render(); $("vCidade").parentElement.scrollTop = 0;
}

// eventos
$("segMod").addEventListener("click", e => { const b = e.target.closest("button"); if (b) { modelo = b.dataset.v; render(); } });
$("segModo").addEventListener("click", e => { const b = e.target.closest("button"); if (b) { modo = b.dataset.v; render(); } });
$("lista").addEventListener("click", e => { const tr = e.target.closest("tr"); if (!tr) return; const k = +tr.dataset.k; abrir(k); mapa.setView(marc[k].getLatLng(), Math.max(mapa.getZoom(), 7)); });
$("slider").oninput = () => { iHora = +$("slider").value; modo = "hora"; render(); };
const passo = d => { iHora = (iHora + d + NH) % NH; modo = "hora"; render(); };
$("bAnt").onclick = () => passo(-1);
$("bProx").onclick = () => passo(1);
$("bPlay").onclick = () => {
  if (timer) { clearInterval(timer); timer = null; $("bPlay").textContent = "▶"; }
  else { timer = setInterval(() => passo(1), 350); $("bPlay").textContent = "❚❚"; }
};
document.addEventListener("keydown", e => { if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return; if (e.key === "ArrowRight") passo(1); if (e.key === "ArrowLeft") passo(-1); });
let rz; window.addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => { mapa.invalidateSize(); if (sel >= 0) detalhe(); }, 150); });

render();
mostrarRotulos();
}
</script></body></html>
"""


if __name__ == "__main__":
    main()
