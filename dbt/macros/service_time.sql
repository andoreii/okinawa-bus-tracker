{# Timetable seconds count from midnight Japan time of the service date and can pass 86400. #}
{% macro service_time(service_date, seconds) -%}
(({{ service_date }} + {{ seconds }} * interval '1 second') at time zone 'Asia/Tokyo')
{%- endmacro %}
