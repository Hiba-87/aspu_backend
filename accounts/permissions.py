from rest_framework.permissions import BasePermission, SAFE_METHODS


class PasswordChangeNotRequired(BasePermission):
    message = 'يجب تغيير كلمة المرور قبل استخدام النظام.'

    def has_permission(self, request, view):
        user = request.user
        if not user.is_authenticated:
            return True
        if user.roles.filter(code='admin').exists():
            return True
        return not getattr(user, 'must_change_password', False)


class MustChangePassword(BasePermission):
    message = 'لا يمكن تغيير كلمة المرور إلا عند وجود تغيير إجباري.'

    def has_permission(self, request, view):
        user = request.user
        return (
            user.is_authenticated
            and getattr(user, 'must_change_password', False)
        )


class HasAnyRole(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        required_roles = getattr(view, 'required_roles', ())
        return (
            user.is_authenticated
            and bool(required_roles)
            and user.roles.filter(code__in=required_roles).exists()
            and PasswordChangeNotRequired().has_permission(request, view)
        )


class IsAdminOrReadOnlyScoped(BasePermission):
    """
    مدير النظام يملك صلاحية كاملة (قراءة وكتابة).
    الأدوار الأكاديمية تملك صلاحية القراءة وفق نطاقها.
    """
    message = 'ليس لديك صلاحية لتنفيذ هذا الإجراء.'

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False

        user_roles = set(user.roles.values_list('code', flat=True))
        if 'admin' in user_roles:
            return True
        if not PasswordChangeNotRequired().has_permission(request, view):
            return False

        if request.method in SAFE_METHODS:
            allowed_read_roles = getattr(
                view, 'read_roles', {'doctor', 'reviewer'}
            )
            matching_roles = user_roles.intersection(allowed_read_roles)
            if not matching_roles:
                return False

            require_college = getattr(view, 'require_college', True)
            if (
                require_college
                and 'description_manager' not in matching_roles
                and matching_roles.intersection({'doctor', 'reviewer'})
            ):
                profile = getattr(user, 'academic_profile', None)
                if profile is None or profile.college_id is None:
                    return False

            return True

        return False
