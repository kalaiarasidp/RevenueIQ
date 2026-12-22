{% macro snapshot_parameters() %}
  {% set cutoff = var('cutoff') %}
  {% set known = var('known_at') %}
  {% for t in [cutoff, known] %}
    {% if t is not string or not modules.re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', t) %}
      {{ exceptions.raise_compiler_error('Expected UTC YYYY-MM-DDTHH:MM:SSZ') }}
    {% endif %}
    {% do modules.datetime.datetime.strptime(t, '%Y-%m-%dT%H:%M:%SZ') %}
  {% endfor %}
  {% if known < cutoff %}
    {{ exceptions.raise_compiler_error('known_at must be at or after cutoff') }}
  {% endif %}
  select '{{ cutoff }}'::timestamptz cutoff_at, '{{ known }}'::timestamptz known_at
{% endmacro %}

{% macro current_versions(table, key, replaced, predicate='true') %}
    select a.* from {{ source('billing',table) }} a cross join params t
    where a.recorded_at <= t.known_at and {{ predicate }}
      {% if table != 'approved_credits' %}and (a.occurred_at is null or a.occurred_at <= t.cutoff_at){% endif %}
      and not exists (select from {{ source('billing',table) }} b
        where b.{{ replaced }} = a.{{ key }} and b.recorded_at <= t.known_at
        {% if table == 'approved_credits' %}and b.approved_at <= t.cutoff_at
        {% else %}and (b.occurred_at is null or b.occurred_at <= t.cutoff_at){% endif %})
{% endmacro %}

{% macro new_snapshot() %}
  {% if is_incremental() %}
    where not exists (select from {{ this }} old cross join params t
        where old.cutoff_at=t.cutoff_at and old.known_at=t.known_at)
  {% endif %}
{% endmacro %}

{% macro grace_hours() %}
  {% set hours = var('grace_hours',48) %}
  {% if hours is not integer or hours < 0 %}
    {{ exceptions.raise_compiler_error('grace_hours must be a nonnegative integer') }}
  {% endif %}
  {{ return(hours) }}
{% endmacro %}
