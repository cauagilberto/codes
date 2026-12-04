import ipaddress, math

bloco = ipaddress.ip_network("192.168.10.0/24")
requisitos = {
    "Engenharia": 100, "Vendas": 50, "TI": 20,
    "Diretoria": 10, "WAN1": 2, "WAN2": 2,
}

proximo = int(bloco.network_address)
print(f"{'Segmento':<11}{'Hosts':>6} {'Rede':<20}{'Máscara':<17}{'Faixa útil':<33}{'Broadcast'}")
for nome, hosts in sorted(requisitos.items(), key=lambda x: -x[1]):
    h = math.ceil(math.log2(hosts + 2))
    rede = ipaddress.ip_network((proximo, 32 - h))
    util = list(rede.hosts())
    print(f"{nome:<11}{hosts:>6} {str(rede):<20}{str(rede.netmask):<17}"
          f"{str(util[0])+' - '+str(util[-1]):<33}{rede.broadcast_address}")
    proximo = int(rede.broadcast_address) + 1

restante = ipaddress.ip_network(bloco).broadcast_address
livres = int(restante) - proximo + 1
print(f"\nPróximo IP livre: {ipaddress.ip_address(proximo)} | Endereços livres: {livres}")