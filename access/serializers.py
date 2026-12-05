from rest_framework import serializers

from .models import AccessGrant, Department, Employee, PassEvent, Terminal


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "name", "work_start"]


class EmployeeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Employee
        fields = ["id", "employee_no", "full_name", "department", "is_active"]


class TerminalSerializer(serializers.ModelSerializer):
    # secret bu yerda YO'Q: u hech qachon o'qilmaydi va PATCH bilan o'zgarmaydi.
    class Meta:
        model = Terminal
        fields = ["id", "serial", "name", "direction"]


class AccessGrantSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccessGrant
        fields = ["id", "employee", "terminal", "weekdays", "time_from", "time_to"]

    def validate_weekdays(self, value):
        if value is None:
            return value
        valid = isinstance(value, list) and all(
            isinstance(day, int) and not isinstance(day, bool) and 1 <= day <= 7
            for day in value
        )
        if not valid:
            raise serializers.ValidationError("weekdays_must_be_list_of_1_to_7")
        return value


class PassEventSerializer(serializers.ModelSerializer):
    terminal = serializers.CharField(source="terminal.serial", read_only=True)

    class Meta:
        model = PassEvent
        fields = [
            "id", "event_id", "terminal", "employee", "employee_no",
            "occurred_at", "received_at", "direction", "result", "deny_reason",
            "cancelled_at", "cancelled_by", "cancel_reason",
        ]
        read_only_fields = fields