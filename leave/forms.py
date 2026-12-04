from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

from accounts.models import Department
from leave.calendar import today
from leave.models import Holiday, LeaveRequest, LeaveType

User = get_user_model()


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class BootstrapMixin:
    """Adds Bootstrap classes to every widget."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, forms.Select):
                widget.attrs.setdefault("class", "form-select")
            else:
                widget.attrs.setdefault("class", "form-control")


class ApplyForm(BootstrapMixin, forms.Form):
    leave_type = forms.ModelChoiceField(queryset=LeaveType.objects.none(), empty_label="Select leave type")
    start_date = forms.DateField(widget=DateInput())
    end_date = forms.DateField(widget=DateInput())
    reason = forms.CharField(max_length=1000, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["leave_type"].queryset = LeaveType.objects.filter(is_active=True)
        self.fields["start_date"].widget.attrs["min"] = today().isoformat()
        self.fields["end_date"].widget.attrs["min"] = today().isoformat()


class DecisionForm(BootstrapMixin, forms.Form):
    comment = forms.CharField(
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Comment (required when rejecting)"}),
    )


class StatusFilterForm(forms.Form):
    status = forms.ChoiceField(required=False, choices=[("", "All")] + list(LeaveRequest.Status.choices))


class RequestFilterForm(BootstrapMixin, forms.Form):
    employee = forms.ModelChoiceField(queryset=User.objects.none(), required=False, empty_label="All employees")
    leave_type = forms.ModelChoiceField(queryset=LeaveType.objects.all(), required=False, empty_label="All leave types")
    status = forms.ChoiceField(required=False, choices=[("", "All statuses")] + list(LeaveRequest.Status.choices))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = User.objects.order_by("first_name", "last_name")


class EmployeeForm(BootstrapMixin, forms.ModelForm):
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}),
        help_text="Required for new employees. Leave blank to keep the current password.",
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "employee_code", "designation", "department", "role", "manager"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["first_name"].required = True
        self.fields["last_name"].required = True
        managers = User.objects.filter(is_active=True, role__in=[User.Role.MANAGER, User.Role.HR])
        departments = Department.objects.filter(is_active=True)
        if self.instance.pk:
            managers = managers.exclude(pk=self.instance.pk)
            if self.instance.department_id:
                departments = Department.objects.filter(pk=self.instance.department_id) | departments
        self.fields["manager"].queryset = managers.order_by("first_name")
        self.fields["manager"].required = False
        self.fields["manager"].empty_label = "— No reporting manager (HR approves) —"
        self.fields["department"].queryset = departments.distinct().order_by("name")
        self.fields["department"].required = True
        if not self.instance.pk:
            self.fields["password"].required = True
            self.fields["password"].help_text = "Initial password; share it with the employee securely."

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An employee with this email already exists.")
        return email

    def clean_password(self):
        password = self.cleaned_data.get("password")
        if password:
            validate_password(password, self.instance if self.instance.pk else None)
        return password


class DepartmentForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Department
        fields = ["name", "is_active"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if Department.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A department with this name already exists.")
        return name


class LeaveTypeForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = LeaveType
        fields = ["name", "code", "annual_entitlement", "is_paid", "is_active"]
        labels = {"is_paid": "Paid leave (uses balance)", "is_active": "Enabled", "annual_entitlement": "Annual entitlement (days)"}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if LeaveType.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A leave type with this name already exists.")
        return name

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if LeaveType.objects.filter(code__iexact=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A leave type with this code already exists.")
        return code


class HolidayForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Holiday
        fields = ["date", "name"]
        widgets = {"date": DateInput()}


class AllocateForm(BootstrapMixin, forms.Form):
    year = forms.IntegerField(min_value=2000, max_value=2100)
    employee = forms.ModelChoiceField(
        queryset=User.objects.none(), required=False, empty_label="All active employees"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = User.objects.filter(is_active=True).order_by("first_name")


class AdjustForm(BootstrapMixin, forms.Form):
    allocated = forms.IntegerField(min_value=0, label="New allocation (days)")
    reason = forms.CharField(max_length=255)
