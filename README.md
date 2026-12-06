# Barbearia Dois Irmãos

Agendamento online com painel privado por barbeiro, alertas e WhatsApp.

## Como ligar no computador (Windows)

1. Instale o Python 3.10 ou mais novo (python.org), marcando "Add Python to PATH".
2. Extraia o zip e dê dois cliques em `iniciar.bat`.
3. Na primeira vez, cadastre o **barbeiro gerente** na janela preta (nome, WhatsApp, senha).
4. Abra http://localhost:8000. Barbeiros entram em http://localhost:8000/barbeiro/entrar.

Linux/Mac: `pip install -r requirements.txt` e `python iniciar.py`.

**Testar no celular (mesma rede Wi-Fi):** no arquivo `.env`, use `HOST=0.0.0.0`, reinicie e abra
`http://IP-DO-COMPUTADOR:8000`. Sem HTTPS, o celular não mostra notificações do sistema.

## Primeiros passos

1. Em **Gerência**, cadastre o segundo irmão e ajuste serviços e preços (os que vêm prontos são **exemplos**).
2. Cada barbeiro, em **Ajustes**, define dias, expediente (padrão: terça a sábado, 9h–19h, pausa 12h–13h),
   antecedência do lembrete e troca a própria senha.
3. Cada barbeiro, no celular dele, abre o painel e toca em **Ativar alertas**.

## Quem vê o quê

| | Cliente | Barbeiro | Gerente |
|---|---|---|---|
| Horários livres | sim | – | – |
| Próprios agendamentos | sim | os dele | os dele |
| Painel de outro barbeiro | não | não | não |
| Cadastrar barbeiros, serviços; redefinir senhas | não | não | sim |

Como o gerente pode redefinir senhas, ele poderia entrar numa conta depois de trocar a senha dela
(o dono da conta perceberia, porque a senha antiga para de funcionar). Quem tem acesso ao servidor
também tem acesso ao banco de dados.

## Alertas e lembretes

- **Notificações push (grátis):** o barbeiro toca em *Ativar alertas* no painel e o cliente em
  *Ativar lembretes*. Os avisos chegam mesmo com a tela bloqueada. No iPhone, só funciona depois de
  *Adicionar à Tela de Início* e abrir o app pelo ícone (iOS 16.4+). As chaves são criadas sozinhas.
- **Barbeiro recebe:** horário novo, cancelamento e "cliente chegando" (antecedência em Ajustes).
- **Cliente recebe:** lembrete na véspera, lembrete perto do horário e aviso se o barbeiro cancelar.
- **Na Vercel**, os lembretes rodam a cada 15 min pela função privada `api/tarefas.py`
  (Vercel Schedules, aba *Schedules* do projeto). No plano grátis pode haver até 15 min de atraso,
  por isso o aviso ao barbeiro sai até 15 min antes do configurado.
- **Painel aberto:** também mostra aviso na tela e toca som, como antes.

## Senha esquecida

O cliente toca em *Esqueci minha senha* e informa o WhatsApp. O pedido aparece em **Gerência**;
o gerente toca em *Gerar link* e envia pelo WhatsApp. O link vale 24 h, funciona uma vez e o
próprio cliente define a senha (o gerente não fica sabendo qual é).

## Privacidade (LGPD)

Página `/privacidade`, aceite obrigatório no cadastro e *Excluir minha conta* em Meus horários
(cancela os horários futuros e apaga nome, telefone, senha e observações). Revise o texto da
política com quem cuida da parte jurídica da barbearia.

## WhatsApp

### Modo gratuito (já funciona)
Depois de marcar, o cliente toca em **Enviar pedido no WhatsApp**; abre a conversa com o barbeiro
escolhido, com a mensagem pronta. O cliente precisa apertar enviar. O agendamento já fica garantido no
sistema mesmo que ele não envie.

### Modo automático (opcional, pago)
Usa a WhatsApp Business Platform (Cloud API) da Meta. Mensagens de modelo são cobradas por mensagem;
confira a tabela atual da Meta.

1. Crie o app em developers.facebook.com com o produto WhatsApp e registre um número da barbearia
   para ser o remetente.
2. Crie 3 modelos na categoria **Utilidade**, idioma **Português (BR)**:

| Nome | Texto |
|---|---|
| `novo_agendamento` | Novo horário na barbearia: {{1}} marcou {{2}} para {{3}} às {{4}}. Confira seu painel. |
| `agendamento_cancelado` | Aviso: {{1}} cancelou {{2}} de {{3}} às {{4}}. O horário está livre novamente. |
| `lembrete_cliente` | Lembrete: {{1}} chega para {{2}} em {{3}} às {{4}}. Prepare a cadeira. |

3. Depois de aprovados, preencha `WHATSAPP_TOKEN` (token permanente) e `WHATSAPP_PHONE_ID` no `.env`.

Os envios passam por uma fila: se falhar, há até 5 tentativas; o erro fica na tabela `fila_whatsapp`.
Este modo foi testado só com envio simulado, não contra a Meta.

## Publicar na internet (Vercel)

O app roda na Vercel como uma função Python, com banco **Postgres** (o arquivo SQLite não
sobrevive na nuvem). No seu PC ele continua usando SQLite, sem mudar nada.

> Atenção: o plano grátis (Hobby) da Vercel é para uso pessoal e não comercial. Para a
> barbearia em operação, o correto é o plano Pro.

1. **Código no GitHub:** suba esta pasta para um repositório (pode ser privado).
2. **Importar na Vercel:** vercel.com > Add New > Project > escolha o repositório > Deploy.
   A Vercel encontra o `index.py` e o `requirements.txt` sozinha.
3. **Banco:** no projeto, aba **Storage** > Create Database > **Neon (Postgres)** > conecte ao
   projeto. Ela cria a variável `DATABASE_URL` automaticamente.
4. **Variáveis** (Settings > Environment Variables):
   - `SECRET_KEY`: uma frase longa e aleatória (ex.: gere em 1password.com/password-generator).
   - `CODIGO_PRIMEIRO_ACESSO`: um código só seu, usado uma vez.
5. **Redeploy** (Deployments > ... > Redeploy) para aplicar as variáveis.
6. Abra `https://SEU-PROJETO.vercel.app/primeiro-acesso`, informe o código e cadastre o gerente.
   A página some depois disso.
7. A plaquinha com QR fixo fica em `https://SEU-PROJETO.vercel.app/placa`.

Como funciona sem servidor ligado:
- Lembretes e envios do WhatsApp automático acontecem quando o painel do barbeiro consulta
  (a cada 15 s com o painel aberto) e logo após cada agendamento.
- Limite de tentativas de login e travas de horário ficam no banco.
- Arquivos de `public/` são servidos direto pela CDN da Vercel.

Também roda em qualquer servidor com Python: defina `DATABASE_URL` (ou use SQLite com disco
persistente), `SECRET_KEY`, `HTTPS=1`, `ATRAS_DE_PROXY=1` e rode `python iniciar.py`.

## Manutenção

- `python gerenciar.py backup` — copia o banco (faça com frequência).
- `pip install -r requirements-dev.txt && python -m pytest` — testes (defina `TESTE_POSTGRES` para rodar também no Postgres).

## Estrutura

    app/agenda.py       regras de horário (reserva, cancelamento, bloqueio, lembrete)
    app/db.py           tabelas (SQLite ou Postgres); `ocupacoes` impede horário duplicado no próprio banco
    app/seguranca.py    sessão, permissões, CSRF, limite de login
    app/whatsapp.py     link wa.me, Cloud API e fila
    app/rotas/          telas do cliente, do barbeiro e do gerente
    app/templates/      telas
    public/             CSS, JS, ícones e fontes (servidos pela CDN na Vercel)
    index.py            entrada para a Vercel

## Limites desta versão

- O telefone do cliente não é confirmado por código.
- Senha esquecida do gerente: não há tela; outro gerente redefine, ou use `python gerenciar.py criar-gerente`.
- Não há pagamento online.
