from django.db import models
from django.utils import timezone
from django.contrib.auth.hashers import check_password as django_check_password, make_password

TIPOS_PAGO = [
    ('EFECTIVO', 'Efectivo'),
    ('DEBITO', 'Débito'),
    ('CREDITO', 'Crédito'),
    ('TRANSFERENCIA', 'Transferencia'),
    ('FIADO', 'Fiado'),
]

class PuntoVenta(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    ubicacion = models.CharField(max_length=200, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre

class Usuario(models.Model):
    username = models.CharField(max_length=100, unique=True)
    nombre = models.CharField(max_length=150, default='')
    password = models.CharField(max_length=128)
    rol = models.CharField(max_length=20, choices=[
        ('ADMIN','ADMIN'),('CAJERO','CAJERO'),('MESERO','MESERO'),('COCINA','COCINA'),
    ])
    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.SET_NULL, null=True, blank=True)
    activo = models.BooleanField(default=True)
    creado = models.DateTimeField(auto_now_add=True)
    intentos_fallidos = models.IntegerField(default=0)
    bloqueado_hasta = models.DateTimeField(null=True, blank=True)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    def set_password(self, raw):
        self.password = make_password(raw)

    def check_password(self, raw):
        if not self.password or not raw:
            return False
        if self.password.startswith(('pbkdf2_', 'argon2', 'bcrypt', 'scrypt', 'md5$')):
            try:
                return django_check_password(raw, self.password)
            except Exception:
                return False
        if self.password == raw:
            self.password = make_password(raw)
            self.save(update_fields=['password'])
            return True
        return False

    def save(self, *args, **kwargs):
        if self.password and not self.password.startswith(('pbkdf2_', 'argon2', 'bcrypt', 'scrypt', 'md5$')):
            self.password = make_password(self.password)
        super().save(*args, **kwargs)

    def esta_bloqueado(self):
        return self.bloqueado_hasta and self.bloqueado_hasta > timezone.now()

class LogAccion(models.Model):
    usuario = models.CharField(max_length=100)
    rol = models.CharField(max_length=20, blank=True)
    accion = models.CharField(max_length=50, choices=[
        ('LOGIN', 'LOGIN'),
        ('LOGOUT', 'LOGOUT'),
        ('CREAR_VENTA', 'CREAR_VENTA'),
        ('APERTURA_JORNADA', 'APERTURA_JORNADA'),
        ('CIERRE_JORNADA', 'CIERRE_JORNADA'),
        ('CREAR_USUARIO', 'CREAR_USUARIO'),
        ('EDITAR_PUNTO', 'EDITAR_PUNTO'),
        ('CAMBIO_MESA', 'CAMBIO_MESA'),
        ('COBRAR_MESA', 'COBRAR_MESA'),
        ('TOMO_PEDIDO', 'TOMO_PEDIDO'),
        ('TERMINO_PEDIDO', 'TERMINO_PEDIDO'),
        ('MARCAR_PAGADO', 'MARCAR_PAGADO'),
    ])
    detalle = models.CharField(max_length=255, blank=True)
    punto_venta = models.CharField(max_length=100, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-fecha']

    def __str__(self):
        return f"{self.fecha} - {self.usuario} - {self.accion}"

class Mesa(models.Model):
    codigo = models.CharField(max_length=10, unique=True)
    estado = models.CharField(max_length=20, default='LIBRE', choices=[
        ('LIBRE', 'LIBRE'),
        ('OCUPADA', 'OCUPADA'),
        ('POR_PAGAR', 'POR_PAGAR'),
    ])
    activa = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.codigo} - {self.estado}"

class Venta(models.Model):
    mesa = models.ForeignKey(Mesa, on_delete=models.CASCADE, null=True, blank=True)
    punto_venta = models.CharField(max_length=100, default='Restaurant', blank=True)
    mesero = models.CharField(max_length=100)
    total = models.IntegerField(default=0)
    fecha = models.DateTimeField(auto_now_add=True)
    pagada = models.BooleanField(default=False)
    tipo_pago = models.CharField(max_length=20, choices=TIPOS_PAGO, default='EFECTIVO')

    def __str__(self):
        mesa_txt = self.mesa.codigo if self.mesa else 'MOSTRADOR'
        return f"Venta {self.id} {mesa_txt} ${self.total}"

class DetalleVenta(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='detalles')
    producto_id = models.CharField(max_length=100)
    nombre_producto = models.CharField(max_length=150)
    precio = models.IntegerField()
    cantidad = models.IntegerField(default=1)
    subtotal = models.IntegerField(default=0)

    def __str__(self):
        return f"{self.nombre_producto} x{self.cantidad}"

class Producto(models.Model):
    nombre = models.CharField(max_length=100)
    precio = models.IntegerField()
    categoria = models.CharField(max_length=50, choices=[
        ('Burgers', 'Burgers'),
        ('Carnes', 'Carnes'),
        ('Ensaladas', 'Ensaladas'),
        ('Agregados', 'Agregados'),
        ('Postres', 'Postres'),
        ('Bebidas', 'Bebidas'),
        ('Peluches', 'Peluches'),
        ('Heladeria', 'Heladeria'),
        ('Tirolesa', 'Tirolesa'),
        ('Entretencion', 'Entretencion'),
        ('General', 'General'),
    ], default='General')
    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.SET_NULL, null=True, blank=True)
    imagen = models.CharField(max_length=100, blank=True, help_text="Ej: img/productos/safariburguer.jpg")
    foto = models.ImageField(upload_to='productos/', null=True, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre} - ${self.precio}"

class Ticket(models.Model):
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, related_name='tickets')
    numero = models.CharField(max_length=20, unique=True)
    mesa_codigo = models.CharField(max_length=10)
    mesero = models.CharField(max_length=100)
    total = models.IntegerField(default=0)
    tipo = models.CharField(max_length=20, default='BOLETA', choices=[
        ('COCINA', 'COCINA'),
        ('BAR', 'BAR'),
        ('BOLETA', 'BOLETA'),
    ])
    tipo_pago = models.CharField(max_length=20, choices=TIPOS_PAGO, default='EFECTIVO')
    fecha = models.DateTimeField(auto_now_add=True)
    pagada = models.BooleanField(default=True)

    class Meta:
        ordering = ['-fecha']

    def __str__(self):
        return f"{self.numero} - Mesa {self.mesa_codigo} ${self.total}"

class Pedido(models.Model):
    mesa = models.ForeignKey(Mesa, on_delete=models.CASCADE)
    mesero = models.CharField(max_length=50)
    items = models.TextField()
    total = models.IntegerField(default=0)
    estado = models.CharField(max_length=20, default='PENDIENTE')
    tiempo_servido = models.CharField(max_length=10, blank=True, null=True)
    creado = models.DateTimeField(auto_now_add=True)
    tipo_pago = models.CharField(max_length=20, choices=TIPOS_PAGO, default='EFECTIVO')
    trabajador_nombre = models.CharField(max_length=100, blank=True, default='')

    def __str__(self):
        return f"Mesa {self.mesa.codigo} - {self.estado}"

class AperturaJornada(models.Model):
    punto_venta = models.ForeignKey(PuntoVenta, on_delete=models.CASCADE, null=True, blank=True, related_name='jornadas')
    usuario = models.CharField(max_length=100)
    fecha = models.DateField(auto_now_add=True)
    hora_apertura = models.DateTimeField(auto_now_add=True)
    hora_cierre = models.DateTimeField(null=True, blank=True)
    monto_inicial = models.IntegerField(default=0)
    monto_final = models.IntegerField(null=True, blank=True)
    abierta = models.BooleanField(default=True)

    def __str__(self):
        punto = self.punto_venta.nombre if self.punto_venta else "Sin punto"
        return f"{punto} - {self.usuario} - {'ABIERTA' if self.abierta else 'CERRADA'}"

class TrabajadorFiado(models.Model):
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100, blank=True, default='')
    rut = models.CharField(max_length=20, unique=True)
    cargo = models.CharField(max_length=100, blank=True, default='')
    telefono = models.CharField(max_length=20, blank=True, default='')
    activo = models.BooleanField(default=True)
    fecha_registro = models.DateTimeField(auto_now_add=True)
    punto_asignado = models.CharField(max_length=100, blank=True, default='')

    def __str__(self):
        return f"{self.nombre} {self.apellido}".strip()

class Fiado(models.Model):
    trabajador = models.ForeignKey(TrabajadorFiado, on_delete=models.SET_NULL, null=True, blank=True)
    venta = models.ForeignKey(Venta, on_delete=models.CASCADE, null=True, blank=True)
    monto = models.IntegerField(default=0)
    rut = models.CharField(max_length=20, blank=True, default='')
    fecha = models.DateTimeField(auto_now_add=True)
    pagado = models.BooleanField(default=False)
    fecha_pago = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        nombre = f"{self.trabajador.nombre} {self.trabajador.apellido}".strip() if self.trabajador else "Sin trabajador"
        return f"Fiado para {nombre} - ${self.monto}"