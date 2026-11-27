# Smoobu voor Home Assistant

Custom integratie (HACS) die je Smoobu-boekingen en gastcommunicatie in Home Assistant zet.

## Wat je krijgt

**Agenda's**
- `calendar.<account>_alle_boekingen`: alle boekingen van alle accommodaties
- `calendar.<accommodatie>_boekingen`: één agenda per accommodatie

Elke boeking loopt van de inchecktijd op de aankomstdag tot de uitchecktijd op de vertrekdag. In de omschrijving staan het aantal gasten, de nachten, het kanaal, het telefoonnummer, het e-mailadres, de prijs, de notitie en het Smoobu-ID. Blader je in de agenda verder dan het opgehaalde venster, dan haalt de integratie die periode los op bij Smoobu.

**Sensoren (account)**
- Ongelezen berichten
- Laatste bericht: in het attribuut `threads` staan de laatste 20 gesprekken
- Aankomsten vandaag en vertrekken vandaag (de boekingen staan in het attribuut `bookings`)
- Boekingen komende 30 dagen

**Per accommodatie**
- `binary_sensor.<accommodatie>_bezet`
- `sensor.<accommodatie>_huidige_gast`
- `sensor.<accommodatie>_volgende_aankomst` (tijdstempel)

**Acties**
- `smoobu.send_message`: stuurt een bericht naar de gast (of een interne host-notitie)
- `smoobu.get_messages`: geeft het volledige gesprek van een boeking terug (response)
- `smoobu.refresh`: haalt alles direct opnieuw op

**Events voor automatiseringen**
- `smoobu_new_message`: nieuw bericht in een gesprek
- `smoobu_new_reservation`: nieuwe boeking
- `smoobu_webhook`: elke ruwe webhook van Smoobu (alleen als de webhook aanstaat)

## Installeren

1. HACS → Integraties → ⋮ → *Aangepaste repositories* → URL van deze repo, categorie *Integratie*.
   Zonder HACS kopieer je de map `custom_components/smoobu` naar `/config/custom_components/`.
2. Herstart Home Assistant.
3. In Smoobu ga je naar **Instellingen → Geavanceerd → API-sleutels**. Maak een sleutel aan, klik **Generate Secret** en kopieer de sleutel en het secret. Het secret zie je maar één keer.
4. In HA ga je naar **Instellingen → Apparaten & diensten → Integratie toevoegen → Smoobu** en vul je de sleutel en het secret in.

> Sinds 31 oktober 2026 accepteert Smoobu alleen nog HMAC-ondertekende verzoeken (sleutel + secret). Een oude API-sleutel zonder secret werkt dus niet meer.

## Opties

Onder **Configureren** stel je in:

| Optie | Standaard |
|---|---|
| Ophaalinterval | 10 min |
| Dagen terug / vooruit | 30 / 365 |
| Standaard in- en uitchecktijd (als Smoobu die niet heeft) | 15:00 / 11:00 |
| Geblokkeerde periodes tonen | aan |
| Smoobu-webhook (directe updates) | uit |

Met de webhook aan registreert de integratie zelf een URL bij Smoobu: de Nabu Casa-cloudhook of anders je externe HTTPS-URL. Nieuwe boekingen en berichten komen dan direct binnen, zonder te wachten op het interval.

## Voorbeelden

### Melding bij een nieuw gastbericht

```yaml
alias: Smoobu – nieuw bericht
triggers:
  - trigger: event
    event_type: smoobu_new_message
actions:
  - action: notify.notify
    data:
      title: "Bericht van {{ trigger.event.data.guest }} ({{ trigger.event.data.apartment }})"
      message: "{{ trigger.event.data.subject }} – {{ trigger.event.data.text[:200] }}"
```

### Gesprek ophalen in een script

```yaml
action: smoobu.get_messages
data:
  reservation_id: 123456
response_variable: gesprek
```

### Dashboard

```yaml
type: vertical-stack
cards:
  - type: calendar
    initial_view: dayGridMonth
    entities:
      - calendar.smoobu_alle_boekingen
  - type: markdown
    title: Gesprekken
    content: >
      {% for t in state_attr('sensor.smoobu_laatste_bericht', 'threads') or [] %}
      **{{ t.guest }}** · {{ t.apartment }} · {{ t.created_at }}  
      {{ t.text[:150] }}

      {% endfor %}
```

Je entity-ID's kunnen afwijken, afhankelijk van de naam van je account en accommodaties.
