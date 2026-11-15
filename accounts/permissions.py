from rest_framework.permissions import BasePermission


class PasswordChangeNotRequired(BasePermission):
    message = 'يجب تغيير كلمة المرور قبل استخدام النظام.'

    def has_permission(self, request, view):
        return not getattr(request.user, 'must_change_password', False)


class HasAnyRole(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        required_roles = getattr(view, 'required_roles', ())
        return (
            user.is_authenticated
            and bool(required_roles)
            and user.roles.filter(code__in=required_roles).exists()
        )
