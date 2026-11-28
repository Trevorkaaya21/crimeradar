{# Trim text and turn the source's blanks and "-" placeholders into NULL. #}
{% macro clean_text(column) -%}
    nullif(nullif(trim({{ column }}), ''), '-')
{%- endmacro %}
